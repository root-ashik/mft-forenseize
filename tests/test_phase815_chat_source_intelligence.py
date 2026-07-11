"""Phase 8.1.5 — Chat Source Intelligence Engine tests."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.chat_intelligence.artifact_classifier import (
    SOURCE_ENCRYPTED_BACKUP,
    SOURCE_EXPORT,
    SOURCE_MEDIA,
    SOURCE_SQLITE,
    SOURCE_WAL,
    classify_path,
)
from core.chat_intelligence.chat_source_analyzer import analyze_application
from core.chat_intelligence.chat_source_engine import ChatSourceEngine, REPORT_FILENAME
from core.chat_intelligence.recoverability_engine import (
    RECOVERABILITY_EXCELLENT,
    RECOVERABILITY_GOOD,
    RECOVERABILITY_LIMITED,
    RECOVERABILITY_MINIMAL,
    RECOVERABILITY_UNAVAILABLE,
    RECOVERABILITY_VERY_GOOD,
)
from core.chat_intelligence.source_priority import rank_sources
from core.chat_intelligence.artifact_classifier import ClassifiedSource


def _sqlite_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE message (_id INTEGER PRIMARY KEY, data TEXT)")
    conn.commit()
    conn.close()


def _evidence_entry(rel_path: str, *, collector: str = "", sha256: str = "abc") -> dict:
    return {
        "path": rel_path,
        "collector": collector,
        "sha256": sha256,
        "source_path": f"/remote/{Path(rel_path).name}",
    }


class ClassifierTests(unittest.TestCase):
    def test_sqlite_and_encrypted_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "msgstore.db"
            _sqlite_file(db)
            sqlite = classify_path(str(db), acquired=True, category_hint="databases")
            self.assertEqual(sqlite.source_type, SOURCE_SQLITE)
            self.assertTrue(sqlite.parser_ready)

            crypt = classify_path("/x/msgstore.db.crypt14", acquired=True, category_hint="backups")
            self.assertEqual(crypt.source_type, SOURCE_ENCRYPTED_BACKUP)
            self.assertFalse(crypt.parser_ready)


class WhatsAppIntelligenceTests(unittest.TestCase):
    def test_sqlite_plus_wal_excellent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "com.whatsapp" / "msgstore.db"
            wal = evidence / "whatsapp_databases" / "com.whatsapp" / "msgstore.db-wal"
            _sqlite_file(db)
            wal.write_bytes(b"wal-content")

            index = [
                _evidence_entry("evidence/whatsapp_databases/com.whatsapp/msgstore.db", collector="whatsapp_media"),
                _evidence_entry("evidence/whatsapp_databases/com.whatsapp/msgstore.db-wal", collector="whatsapp_media"),
            ]
            report = analyze_application("whatsapp", evidence_index=index, evidence_root=evidence, device_root=device)
            self.assertIn(report["recoverability"], {RECOVERABILITY_EXCELLENT, RECOVERABILITY_VERY_GOOD})
            self.assertIn("SQLite", report["recommended_strategy"])

    def test_backup_plus_media_strategy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device = root / "devices" / "dev1"
            evidence = device / "evidence"
            crypt = evidence / "whatsapp_databases" / "msgstore.db.crypt14"
            media = evidence / "whatsapp_images" / "photo.jpg"
            crypt.parent.mkdir(parents=True)
            crypt.write_bytes(b"encrypted")
            media.parent.mkdir(parents=True)
            media.write_bytes(b"jpg")

            discovery = {
                "sources": [
                    {
                        "category": "databases",
                        "remote_path": "/data/data/com.whatsapp/databases/msgstore.db",
                        "accessible": False,
                        "reason_unavailable": "Sandbox restricted",
                        "app_key": "whatsapp",
                        "package_name": "com.whatsapp",
                        "metadata": {},
                    }
                ],
                "packages": {"whatsapp": {"installed": True}},
            }
            index = [
                _evidence_entry("evidence/whatsapp_databases/msgstore.db.crypt14", collector="whatsapp_media"),
                _evidence_entry("evidence/whatsapp_images/photo.jpg", collector="whatsapp_media"),
            ]
            report = analyze_application(
                "whatsapp",
                evidence_index=index,
                evidence_root=evidence,
                device_root=device,
                discovery=discovery,
            )
            self.assertIn("Encrypted Backup", report["recommended_strategy"])
            self.assertIn("Media", report["recommended_strategy"])
            self.assertIn(report["recoverability"], {RECOVERABILITY_LIMITED, RECOVERABILITY_MINIMAL})


class TelegramIntelligenceTests(unittest.TestCase):
    def test_telegram_sqlite_acquired(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "telegram_databases" / "cache4.db"
            _sqlite_file(db)
            index = [_evidence_entry("evidence/telegram_databases/cache4.db", collector="telegram_media")]
            report = analyze_application("telegram", evidence_index=index, evidence_root=evidence, device_root=device)
            self.assertGreaterEqual(report["recoverability_score"], 85)


class SignalIntelligenceTests(unittest.TestCase):
    def test_signal_encrypted_not_parser_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "signal_databases" / "signal.db"
            db.parent.mkdir(parents=True)
            db.write_bytes(b"not-sqlite-encrypted")
            index = [_evidence_entry("evidence/signal_databases/signal.db", collector="signal_media")]
            report = analyze_application("signal", evidence_index=index, evidence_root=evidence, device_root=device)
            best = report.get("best_source") or {}
            self.assertFalse(best.get("parser_ready", True))


class MessengerIntelligenceTests(unittest.TestCase):
    def test_messenger_threads_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "messenger_databases" / "threads_db2"
            _sqlite_file(db)
            index = [_evidence_entry("evidence/messenger_databases/threads_db2", collector="messenger_media")]
            report = analyze_application("messenger", evidence_index=index, evidence_root=evidence, device_root=device)
            self.assertGreater(report["recoverability_score"], 80)


class InstagramIntelligenceTests(unittest.TestCase):
    def test_instagram_direct_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "instagram_databases" / "direct.db"
            _sqlite_file(db)
            index = [_evidence_entry("evidence/instagram_databases/direct.db", collector="instagram_media")]
            report = analyze_application("instagram", evidence_index=index, evidence_root=evidence, device_root=device)
            self.assertGreater(report["recoverability_score"], 80)


class MissingSourceTests(unittest.TestCase):
    def test_missing_db_media_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            media = evidence / "whatsapp_images" / "only.jpg"
            media.parent.mkdir(parents=True)
            media.write_bytes(b"x")
            index = [_evidence_entry("evidence/whatsapp_images/only.jpg", collector="whatsapp_media")]
            report = analyze_application("whatsapp", evidence_index=index, evidence_root=evidence, device_root=device)
            self.assertEqual(report["recoverability"], RECOVERABILITY_MINIMAL)
            self.assertEqual(report["recommended_strategy"], "Media")

    def test_nothing_acquired_unavailable(self) -> None:
        report = analyze_application("whatsapp", evidence_index=[], evidence_root=Path("."), device_root=Path("."))
        self.assertEqual(report["recoverability"], RECOVERABILITY_UNAVAILABLE)


class ExportOnlyTests(unittest.TestCase):
    def test_export_only_good(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            export = evidence / "whatsapp_documents" / "chat_export.txt"
            export.parent.mkdir(parents=True)
            export.write_text("Chat export content", encoding="utf-8")
            index = [_evidence_entry("evidence/whatsapp_documents/chat_export.txt", collector="whatsapp_media")]
            report = analyze_application("whatsapp", evidence_index=index, evidence_root=evidence, device_root=device)
            self.assertEqual(report["recoverability"], RECOVERABILITY_GOOD)
            self.assertEqual(report["recommended_strategy"], "Export")


class EngineAPITests(unittest.TestCase):
    def test_engine_api_and_report_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "msgstore.db"
            _sqlite_file(db)
            index = [_evidence_entry("evidence/whatsapp_databases/msgstore.db", collector="whatsapp_media")]
            (device / "evidence_index.json").write_text(json.dumps(index), encoding="utf-8")

            engine = ChatSourceEngine(
                device_root=device,
                evidence_root=evidence,
                case_number="CASE-815",
                device_id="dev1",
            )
            engine.analyze(discovery_by_app={}, write_report=True)
            self.assertTrue((device / REPORT_FILENAME).exists())
            self.assertIsNotNone(engine.best_source("whatsapp"))
            self.assertNotEqual(engine.recoverability("whatsapp"), RECOVERABILITY_UNAVAILABLE)
            self.assertTrue(engine.available_sources("whatsapp"))
            strategy = engine.recommended_strategy("whatsapp")
            self.assertIn("strategy", strategy)


class PriorityTests(unittest.TestCase):
    def test_sqlite_ranks_before_media(self) -> None:
        sources = [
            ClassifiedSource(source_type=SOURCE_MEDIA, label="m", path="/m", acquired=True, quality_percent=30),
            ClassifiedSource(source_type=SOURCE_SQLITE, label="d", path="/d", acquired=True, quality_percent=90, parser_ready=True),
            ClassifiedSource(source_type=SOURCE_WAL, label="w", path="/w", acquired=True, quality_percent=98),
        ]
        ranked = rank_sources(sources, acquired_only=True)
        self.assertEqual(ranked[0].source_type, SOURCE_SQLITE)


class MultipleSourcesTests(unittest.TestCase):
    def test_multiple_acquired_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            device = Path(tmp) / "devices" / "dev1"
            evidence = device / "evidence"
            db = evidence / "whatsapp_databases" / "msgstore.db"
            export = evidence / "whatsapp_documents" / "export.txt"
            media = evidence / "whatsapp_images" / "a.jpg"
            _sqlite_file(db)
            export.parent.mkdir(parents=True)
            export.write_text("export", encoding="utf-8")
            media.parent.mkdir(parents=True)
            media.write_bytes(b"j")

            index = [
                _evidence_entry("evidence/whatsapp_databases/msgstore.db", collector="whatsapp_media"),
                _evidence_entry("evidence/whatsapp_documents/export.txt", collector="whatsapp_media"),
                _evidence_entry("evidence/whatsapp_images/a.jpg", collector="whatsapp_media"),
            ]
            report = analyze_application("whatsapp", evidence_index=index, evidence_root=evidence, device_root=device)
            self.assertGreaterEqual(len(report["acquired_sources"]), 3)
            self.assertEqual(report["best_source"]["source_type"], SOURCE_SQLITE)


if __name__ == "__main__":
    unittest.main()
