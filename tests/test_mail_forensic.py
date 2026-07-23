"""Tests for forensic mail import."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.mail.engine import MailInvestigationEngine
from core.mail.folder_inference import infer_folder_from_path
from core.mail.header_analysis import analyze_headers
from core.mail.source_profiles import detect_source_profile, supported_import_labels
from core.mail.parsers.rfc822_parser import parse_eml_file, parse_rfc822_bytes
from core.mail.path_utils import sanitize_filename
from core.mail.preview import build_message_reading_html, sanitize_html_body


class MailPreviewTests(unittest.TestCase):
    def test_message_reading_html_includes_headers(self) -> None:
        html = build_message_reading_html(
            {
                "subject": "Test Subject",
                "sender": "Alice <alice@example.com>",
                "recipients_to": "Bob <bob@example.com>",
                "date_utc": "2026-07-17 12:00:00",
                "body_plain": "Hello",
                "source_format": "msg",
            }
        )
        self.assertIn("Test Subject", html)
        self.assertIn("alice@example.com", html)
        self.assertIn("MSG", html)

    def test_sanitize_html_body_removes_script(self) -> None:
        cleaned = sanitize_html_body('<p>Hi</p><script>alert(1)</script>')
        self.assertNotIn("script", cleaned.lower())


class MailForensicTests(unittest.TestCase):
    def test_supported_import_labels(self) -> None:
        labels = supported_import_labels()
        self.assertIn("MBOX", labels)
        self.assertIn("Gmail Takeout Mail", labels)

    def test_detect_gmail_takeout_profile(self) -> None:
        profile = detect_source_profile(Path("C:/Takeout/Mail/All mail Including Spam and Trash.mbox"))
        self.assertIsNotNone(profile)
        self.assertEqual(profile.key, "gmail_takeout")

    def test_folder_inference_from_path(self) -> None:
        self.assertEqual(infer_folder_from_path(Path("/mail/Sent Items/msg.eml")), "Sent")
        self.assertEqual(infer_folder_from_path(Path("/mail/Inbox/msg.eml")), "Inbox")

    def test_header_analysis_extracts_message_id(self) -> None:
        analysis = analyze_headers("Message-ID: <abc@example.com>\nFrom: a@b.com\n")
        self.assertIn("abc@example.com", analysis.get("message_id", ""))

    def test_parse_eml_extracts_subject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            eml = root / "sample.eml"
            eml.write_text(
                "From: Alice <alice@example.com>\n"
                "To: Bob <bob@example.com>\n"
                "Subject: Forensic Sample\n"
                "Message-ID: <test-1@example.com>\n"
                "Date: Thu, 17 Jul 2026 12:00:00 +0000\n"
                "\n"
                "Hello Bob.\n",
                encoding="utf-8",
            )
            record = parse_eml_file(eml, root / "staging")
            self.assertEqual(record.subject, "Forensic Sample")
            self.assertIn("alice@example.com", record.sender)

    def test_import_eml_indexes_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_root = root / "cases"
            case_number = "MAIL-TEST"
            eml = root / "sample.eml"
            eml.write_text(
                "From: Alice <alice@example.com>\n"
                "To: Bob <bob@example.com>\n"
                "Subject: Indexed Mail\n"
                "Message-ID: <test-2@example.com>\n"
                "\n"
                "Body text.\n",
                encoding="utf-8",
            )
            db_path = root / "test_evidence.db"
            from core.evidence_manager import EvidenceManager

            engine = MailInvestigationEngine(
                case_number,
                cases_root=cases_root,
                evidence_manager=EvidenceManager(str(db_path)),
            )
            result = engine.import_path(eml)
            self.assertEqual(result.messages_indexed, 1)
            self.assertEqual(engine.message_count(), 1)

    def test_gmail_labels_map_to_sent_and_spam(self) -> None:
        from core.mail.folder_inference import infer_folder_from_gmail_labels

        self.assertEqual(infer_folder_from_gmail_labels("Sent"), "Sent")
        self.assertEqual(infer_folder_from_gmail_labels("Spam"), "Spam")
        self.assertEqual(infer_folder_from_gmail_labels("Inbox,Category social,Unread"), "Inbox")
        self.assertEqual(infer_folder_from_gmail_labels("Bin"), "Trash")

    def test_split_headers_handles_lf_only(self) -> None:
        from core.mail.parsers.rfc822_parser import _split_headers_raw

        raw = b"From: a@test.com\nSubject: Hi\n\nBody"
        headers = _split_headers_raw(raw)
        self.assertIn("Subject: Hi", headers)

    def test_fast_mbox_skips_eml_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            raw = (
                b"From: Alice <alice@example.com>\r\n"
                b"To: Bob <bob@example.com>\r\n"
                b"Subject: Fast Import\r\n"
                b"Message-ID: <fast-1@example.com>\r\n"
                b"\r\n"
                b"Hello.\r\n"
            )
            mbox = root / "sample.mbox"
            mbox.write_bytes(b"From fast_import\r\n" + raw)
            record = parse_rfc822_bytes(
                raw,
                source_path=str(mbox),
                source_format="mbox",
                staging_dir=staging,
                message_index=3,
                fast_bulk=True,
            )
            self.assertEqual(record.source_path, str(mbox))
            self.assertFalse((staging / "messages").exists())
            self.assertTrue(record.metadata.get("attachments_deferred") is False)
            self.assertEqual(record.metadata.get("mbox_index"), 3)

    def test_mbox_attachment_path_is_windows_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staging = root / "staging"
            raw = (
                b"From: Alice <alice@example.com>\r\n"
                b"To: Bob <bob@example.com>\r\n"
                b"Subject: Attachment Sample\r\n"
                b"Message-ID: <test-3@example.com>\r\n"
                b'MIME-Version: 1.0\r\n'
                b'Content-Type: multipart/mixed; boundary="bound"\r\n'
                b"\r\n"
                b"--bound\r\n"
                b"Content-Type: text/plain\r\n"
                b"\r\n"
                b"See attached.\r\n"
                b"--bound\r\n"
                b'Content-Type: application/pdf; name="report.pdf"\r\n'
                b"Content-Disposition: attachment; filename=\"report.pdf\"\r\n"
                b"Content-Transfer-Encoding: base64\r\n"
                b"\r\n"
                b"JVBERi0xLjQ=\r\n"
                b"--bound--\r\n"
            )
            record = parse_rfc822_bytes(
                raw,
                source_path=str(root / "All mail Including Spam and Trash.mbox"),
                source_format="mbox",
                staging_dir=staging,
                message_index=7,
            )
            self.assertTrue(record.attachments)
            local_path = Path(record.attachments[0].local_path)
            self.assertTrue(local_path.is_file())
            self.assertNotIn(":", local_path.name)
            self.assertTrue(local_path.name.startswith(sanitize_filename(record.message_key)))

    def test_folder_import_collects_eml_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases_root = root / "cases"
            folder = root / "maildrop"
            folder.mkdir()
            (folder / "a.eml").write_text(
                "From: a@test.com\nTo: b@test.com\nSubject: A\n\nBody A.\n",
                encoding="utf-8",
            )
            (folder / "b.eml").write_text(
                "From: b@test.com\nTo: a@test.com\nSubject: B\n\nBody B.\n",
                encoding="utf-8",
            )
            engine = MailInvestigationEngine("MAIL-FOLDER", cases_root=cases_root)
            result = engine.import_path(folder)
            self.assertEqual(result.messages_indexed, 2)


class MailImportDialogTests(unittest.TestCase):
    def test_file_filter_includes_mbox(self) -> None:
        from ui.mail_import_dialog import MAIL_FILE_FILTER, mail_name_filters

        filters = mail_name_filters()
        self.assertTrue(filters[0].startswith("MBOX Archives"))
        self.assertIn("*.mbox", filters[0])
        self.assertIn("*.mbox", filters[1])
        self.assertIn("*.mbox", MAIL_FILE_FILTER)


class DeveloperEasterEggTests(unittest.TestCase):
    def test_seven_clicks_trigger_dialog(self) -> None:
        from unittest.mock import patch

        from PySide6.QtWidgets import QApplication, QWidget

        from ui.developer_signature import _CLICKS_REQUIRED, _EasterEggClickTracker

        app = QApplication.instance() or QApplication([])
        _EasterEggClickTracker._reset()
        host = QWidget()

        with patch("ui.developer_signature.DeveloperInformationDialog") as dialog_cls:
            for _ in range(_CLICKS_REQUIRED):
                _EasterEggClickTracker.register(host)
            dialog_cls.assert_called_once()


if __name__ == "__main__":
    unittest.main()
