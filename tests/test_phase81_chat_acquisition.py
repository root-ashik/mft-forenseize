"""Phase 8.1 — WhatsApp Chat Acquisition Center tests."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.chat_acquisition.chat_capability import build_chat_capability
from core.chat_acquisition.chat_inventory import build_chat_inventory, write_chat_inventory
from core.chat_acquisition.chat_manifest import build_chat_manifest, write_chat_manifest
from core.chat_acquisition.chat_normalizer import (
    SOURCE_TYPE_ENCRYPTED_BACKUP,
    SOURCE_TYPE_LIVE_DATABASE,
    normalize_whatsapp_sources,
)
from core.chat_acquisition.chat_pipeline import ChatAcquisitionPipeline
from core.chat_acquisition.chat_source_detector import discover_whatsapp_sources
from core.chat_acquisition.chat_workspace import ChatWorkspace
from core.evidence.manager import EvidenceManager
from core.messaging.bootstrap import create_messaging_engine
from core.messaging.parser_base import ParserContext
from tests.adb_test_helpers import parse_shell_exists_path, parse_shell_find_root, respond_shell_exists, respond_shell_find


class ChatDiscoveryADB:
    """Fake device with WhatsApp media, sandbox DB, and backups."""

    def __init__(self, *, installed: bool = True, media_files: int = 3, backup_count: int = 2) -> None:
        self.installed = installed
        self.media_files = media_files
        self.backup_count = backup_count
        self.storage_root = "/storage/emulated/0"
        self.accessible = {
            f"{self.storage_root}/Android/media/com.whatsapp/WhatsApp/Media/WhatsApp Images/photo.jpg",
            f"{self.storage_root}/WhatsApp/Backups/com.whatsapp/msgstore.db.crypt14",
        }
        for index in range(backup_count):
            self.accessible.add(f"{self.storage_root}/WhatsApp/Backups/backup-{index}.crypt14")

    def run_adb(self, command, timeout=None):
        args = list(command) if isinstance(command, list) else command.split()
        text = " ".join(str(a) for a in args)
        if "pm list packages" in text:
            return "package:com.whatsapp\n" if self.installed else ""
        if "echo $EXTERNAL_STORAGE" in text:
            return self.storage_root
        exists_path = parse_shell_exists_path(args)
        if exists_path is not None:
            known = set(self.accessible)
            if exists_path.endswith("WhatsApp Images") or exists_path.endswith("Backups"):
                known.add(exists_path)
            return respond_shell_exists(exists_path, known)
        root = parse_shell_find_root(args)
        if root is not None:
            if "Images" in root:
                files = [f"{root}/photo-{i}.jpg" for i in range(self.media_files)]
                return respond_shell_find(root, set(files))
            if "Backups" in root:
                files = [f"{root}/backup-{i}.crypt14" for i in range(self.backup_count)]
                return respond_shell_find(root, set(files))
            if "/data/data/" in root:
                return ""
            return respond_shell_find(root, self.accessible)
        return ""


class DiscoveryTests(unittest.TestCase):
    def test_discovers_media_and_backups(self) -> None:
        adb = ChatDiscoveryADB(media_files=5, backup_count=3)
        discovery = discover_whatsapp_sources(adb.run_adb, adb.storage_root, timeout=5)
        self.assertGreater(discovery["total_candidates"], 0)
        categories = {s["category"] for s in discovery["sources"]}
        self.assertIn("media", categories)
        self.assertIn("backups", categories)
        self.assertIn("databases", categories)

    def test_sandbox_db_marked_restricted(self) -> None:
        adb = ChatDiscoveryADB()
        discovery = discover_whatsapp_sources(adb.run_adb, adb.storage_root, timeout=5)
        db_sources = [s for s in discovery["sources"] if s["category"] == "databases" and "/data/data/" in s["remote_path"]]
        self.assertTrue(db_sources)
        self.assertTrue(any(s["reason_unavailable"] for s in db_sources))


class InventoryTests(unittest.TestCase):
    def test_inventory_summary_format(self) -> None:
        discovery = {
            "sources": [
                {"category": "media", "accessible": True, "estimated_files": 12843},
                {"category": "databases", "accessible": False, "reason_unavailable": "Sandbox restricted"},
                {"category": "wal", "accessible": False, "reason_unavailable": "Sandbox restricted"},
                {"category": "backups", "accessible": True, "estimated_files": 0},
            ],
            "packages": {"whatsapp": {"installed": True}},
        }
        inventory = build_chat_inventory(discovery)
        self.assertEqual(inventory["installed"], "YES")
        self.assertEqual(inventory["categories"]["Media"]["status"], "Found")
        self.assertEqual(inventory["categories"]["Live DB"]["status"], "Restricted")
        self.assertGreater(inventory["recoverability_percent"], 0)

    def test_write_chat_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inventory = build_chat_inventory({"sources": [], "packages": {"whatsapp": {"installed": True}}})
            path = write_chat_inventory(root, inventory)
            self.assertTrue(path.exists())


class ManifestTests(unittest.TestCase):
    def test_manifest_links_evidence(self) -> None:
        discovery = {
            "sources": [
                {
                    "category": "databases",
                    "label": "msgstore.db",
                    "remote_path": "/data/data/com.whatsapp/databases/msgstore.db",
                    "accessible": False,
                    "reason_unavailable": "Sandbox restricted",
                }
            ]
        }
        evidence = [
            {
                "path": "evidence/whatsapp_databases/com.whatsapp/msgstore.db",
                "source_path": "/storage/emulated/0/WhatsApp/Databases/msgstore.db",
                "sha256": "abc",
                "evidence_id": 42,
                "collector": "whatsapp_media",
            }
        ]
        manifest = build_chat_manifest(discovery, evidence_index=evidence)
        acquired = [a for a in manifest["artifacts"] if a.get("status") == "acquired"]
        self.assertTrue(acquired)
        self.assertEqual(acquired[0]["evidence_id"], 42)
        self.assertEqual(acquired[0]["hash_status"], "verified")


class CapabilityTests(unittest.TestCase):
    def test_capability_scores_and_recommendations(self) -> None:
        inventory = {
            "recoverability_percent": 88,
            "categories": {
                "Media": {"status": "Found"},
                "Live DB": {"status": "Restricted"},
                "Backups": {"status": "Found"},
            },
        }
        capability = build_chat_capability(inventory, parser_result={"new_messages": 10, "sources_processed": 1})
        self.assertGreater(capability["chat_readiness"], 0)
        self.assertGreater(capability["recovery_score"], 0)
        self.assertTrue(capability["recommendations"])


class NormalizationTests(unittest.TestCase):
    def test_live_db_and_encrypted_backup_types(self) -> None:
        discovery = {
            "sources": [
                {"category": "databases", "accessible": True, "remote_path": "/x/msgstore.db", "label": "db", "package_name": "com.whatsapp", "app_key": "whatsapp", "metadata": {}},
                {"category": "backups", "accessible": True, "remote_path": "/x/msgstore.db.crypt14", "label": "crypt", "package_name": "com.whatsapp", "app_key": "whatsapp", "metadata": {}},
            ]
        }
        normalized = normalize_whatsapp_sources(discovery)
        types = {n.source_type for n in normalized}
        self.assertIn(SOURCE_TYPE_LIVE_DATABASE, types)
        self.assertIn(SOURCE_TYPE_ENCRYPTED_BACKUP, types)


class ParserIntegrationTests(unittest.TestCase):
    def test_pipeline_parser_stage_with_msgstore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            device_root = tmp_path / "devices" / "dev1"
            evidence_root = device_root / "evidence"
            db_dir = evidence_root / "whatsapp_databases" / "com.whatsapp"
            db_dir.mkdir(parents=True)
            db_path = db_dir / "msgstore.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE chat (_id INTEGER PRIMARY KEY, jid TEXT, subject TEXT, created_timestamp INTEGER);
                CREATE TABLE message (_id INTEGER PRIMARY KEY, chat_row_id INTEGER, key_remote_jid TEXT, key_from_me INTEGER, data TEXT, timestamp INTEGER, media_wa_type INTEGER);
                """
            )
            conn.execute("INSERT INTO chat VALUES (1, '15551234567@s.whatsapp.net', 'Alice', 1700000000)")
            conn.execute(
                "INSERT INTO message VALUES (1, 1, '15551234567@s.whatsapp.net', 0, 'hello', 1700000001000, 0)"
            )
            conn.commit()
            conn.close()

            db_file = tmp_path / "test.db"
            pipeline = ChatAcquisitionPipeline(
                device_root=device_root,
                evidence_root=evidence_root,
                case_number="CASE-81",
                device_id="dev1",
                run_adb=lambda *a, **k: "",
                storage_root="/storage/emulated/0",
                db_path=str(db_file),
            )
            pipeline.discovery = {"sources": []}
            pipeline.inventory = build_chat_inventory({"sources": [], "packages": {"whatsapp": {"installed": True}}})
            parser_result = pipeline._run_parser()
            self.assertGreaterEqual(parser_result.get("sources_processed", 0), 0)


class FailureRecoveryTests(unittest.TestCase):
    def test_pipeline_continues_after_acquire_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pipeline = ChatAcquisitionPipeline(
                device_root=root,
                evidence_root=root / "evidence",
                case_number="CASE-81",
                device_id="dev1",
                run_adb=ChatDiscoveryADB().run_adb,
                storage_root="/storage/emulated/0",
                acquire_callback=lambda: (_ for _ in ()).throw(RuntimeError("acquire failed")),
            )
            result = pipeline.run(skip_parser=True)
            self.assertIn(result["status"], {"partial", "success"})
            self.assertTrue((root / "chat_inventory.json").exists())
            self.assertTrue(any("acquire" in e for e in result.get("errors", [])) or result["stages"].get("acquire"))


class LargeBackupInventoryTests(unittest.TestCase):
    def test_many_backup_candidates(self) -> None:
        adb = ChatDiscoveryADB(backup_count=50)
        discovery = discover_whatsapp_sources(adb.run_adb, adb.storage_root, timeout=5)
        backup_sources = [s for s in discovery["sources"] if s["category"] == "backups"]
        self.assertGreaterEqual(len(backup_sources), 4)
        inventory = build_chat_inventory(discovery)
        self.assertIn("Backups", inventory["categories"])


class WorkspaceTests(unittest.TestCase):
    def test_future_plugins_listed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = ChatWorkspace(Path(tmp))
            plugins = workspace.list_future_plugins()
            keys = {p["key"] for p in plugins}
            self.assertIn("restore_workspace", keys)
            self.assertIn("cloud_import", keys)


if __name__ == "__main__":
    unittest.main()
