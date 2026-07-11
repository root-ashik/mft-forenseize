import json
import tempfile
import unittest
from pathlib import Path

from core.evidence.legacy_migration import migrate_legacy_evidence_index
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.migration_repository import EvidenceMigrationRepository


class LegacyEvidenceMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = Path(self._tmp_dir.name)
        self.db_path = str(self.tmp_dir / "evidence.db")
        self.device_root = self.tmp_dir / "device"
        self.evidence_dir = self.device_root / "evidence" / "documents"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

        self.file_path = self.evidence_dir / "notes.txt"
        self.file_path.write_text("legacy evidence content", encoding="utf-8")

        index_payload = [
            {
                "category": "Documents",
                "subcategory": "documents",
                "path": "evidence/documents/notes.txt",
                "size": self.file_path.stat().st_size,
                "hash": "0" * 64,
                "created": "2026-01-01T00:00:00",
                "modified": "2026-01-01T00:00:00",
                "source": str(self.file_path),
            }
        ]
        (self.device_root / "evidence_index.json").write_text(json.dumps(index_payload), encoding="utf-8")

    def test_imports_legacy_entries_and_marks_migrated(self) -> None:
        imported = migrate_legacy_evidence_index("CASE-LEGACY-1", "device_1", self.device_root, db_path=self.db_path)
        self.assertEqual(imported, 1)

        repository = EvidenceRepository(db_path=self.db_path)
        records = repository.filter(case_number="CASE-LEGACY-1", device_uid="device_1")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["filename"], "notes.txt")
        self.assertEqual(records[0]["category"], "Documents")
        # The legacy index had no md5 -- the importer must compute a real
        # one (chunked), not leave it blank.
        self.assertEqual(len(records[0]["md5"]), 32)

        migrations = EvidenceMigrationRepository(db_path=self.db_path)
        self.assertTrue(migrations.is_migrated("CASE-LEGACY-1", "device_1"))

    def test_second_call_does_not_reimport_or_touch_filesystem(self) -> None:
        first = migrate_legacy_evidence_index("CASE-LEGACY-2", "device_1", self.device_root, db_path=self.db_path)
        self.assertEqual(first, 1)

        # Even if the on-disk index disappears, a second call must be a
        # pure no-op (it should never get far enough to need the file).
        (self.device_root / "evidence_index.json").unlink()
        second = migrate_legacy_evidence_index("CASE-LEGACY-2", "device_1", self.device_root, db_path=self.db_path)
        self.assertEqual(second, 0)

        repository = EvidenceRepository(db_path=self.db_path)
        self.assertEqual(repository.count(case_number="CASE-LEGACY-2", device_uid="device_1"), 1)

    def test_skips_entirely_when_database_already_has_evidence(self) -> None:
        repository = EvidenceRepository(db_path=self.db_path)
        repository.insert(
            {
                "case_number": "CASE-LEGACY-3",
                "device_uid": "device_1",
                "filename": "already-registered.jpg",
                "path": "/already-registered.jpg",
                "size": 10,
                "sha256": "a" * 64,
                "md5": "b" * 32,
                "created_time": "2026-01-01 00:00:00",
                "modified_time": "2026-01-01 00:00:00",
                "acquired_time": "2026-01-01 00:00:00",
                "file_type": "jpg",
            }
        )

        imported = migrate_legacy_evidence_index("CASE-LEGACY-3", "device_1", self.device_root, db_path=self.db_path)
        self.assertEqual(imported, 0)
        # The pre-existing row must be untouched -- no legacy import happened.
        self.assertEqual(repository.count(case_number="CASE-LEGACY-3", device_uid="device_1"), 1)

    def test_no_index_file_marks_migrated_without_error(self) -> None:
        empty_device_root = self.tmp_dir / "device-no-index"
        empty_device_root.mkdir(parents=True, exist_ok=True)

        imported = migrate_legacy_evidence_index("CASE-LEGACY-4", "device_1", empty_device_root, db_path=self.db_path)
        self.assertEqual(imported, 0)

        migrations = EvidenceMigrationRepository(db_path=self.db_path)
        self.assertTrue(migrations.is_migrated("CASE-LEGACY-4", "device_1"))


if __name__ == "__main__":
    unittest.main()
