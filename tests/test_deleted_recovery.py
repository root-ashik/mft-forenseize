"""Tests for deleted data recovery paths, manifest, and service."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.acquisition.deleted_recovery_collector import DeletedRecoveryCollector
from core.recovery.manifest import RecoveryManifest, load_recovery_manifest, write_recovery_manifest
from core.recovery.recovery_engine import classify_recovery_kind, make_recovered_record
from core.recovery.recovery_paths import ORPHAN_EXTENSIONS, iter_recovery_targets
from core.recovery.recovery_service import DeletedRecoveryService


class DeletedRecoveryTests(unittest.TestCase):
    def test_iter_recovery_targets_expands_storage_roots(self) -> None:
        targets = list(iter_recovery_targets(["/storage/emulated/0", "/storage/ABCD-1234"]))
        self.assertTrue(any("/storage/emulated/0/LOST.DIR" in path for path, _ in targets))
        self.assertTrue(any("/storage/ABCD-1234/.Trash" in path for path, _ in targets))

    def test_orphan_extension_detection(self) -> None:
        self.assertTrue(DeletedRecoveryCollector._is_orphan_file("/sdcard/Download/file.tmp"))
        self.assertTrue(DeletedRecoveryCollector._is_orphan_file("/sdcard/DCIM/photo.jpg.bak"))
        self.assertIn("wal", ORPHAN_EXTENSIONS)

    def test_manifest_round_trip(self) -> None:
        manifest = RecoveryManifest()
        with tempfile.TemporaryDirectory() as tmp:
            record = make_recovered_record(
                remote_path="/storage/emulated/0/LOST.DIR/img.jpg",
                local_path=Path(tmp) / "img.jpg",
                location=next(iter_recovery_targets(["/storage/emulated/0"]))[1],
            )
            Path(record.local_path).write_bytes(b"abc")
            manifest.add_file(record)
            manifest.locations_scanned.append("/storage/emulated/0/LOST.DIR")
            target = Path(tmp) / "recovery_manifest.json"
            write_recovery_manifest(target, manifest)
            loaded = load_recovery_manifest(target)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.total_files, 1)
            self.assertEqual(loaded.files[0].filename, "img.jpg")

    def test_classify_recovery_kind(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "photo.jpg"
            image.write_bytes(b"fake")
            self.assertEqual(classify_recovery_kind(image), "image")

    def test_recovery_service_filter(self) -> None:
        service = DeletedRecoveryService()
        records = [
            {
                "filename": "lost.jpg",
                "path": str(Path("C:/cases/demo/evidence/images/lost.jpg")),
                "source_path": "/storage/emulated/0/LOST.DIR/lost.jpg",
                "collector_name": "deleted_file_recovery",
                "size": 100,
                "recovered_flag": 1,
            },
            {
                "filename": "note.txt",
                "path": str(Path("C:/cases/demo/evidence/documents/note.txt")),
                "source_path": "/storage/emulated/0/Download/.Trash/note.txt",
                "collector_name": "deleted_file_recovery",
                "size": 50,
                "recovered_flag": 1,
            },
        ]
        filtered = service.filter_records(records, file_type="image")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["filename"], "lost.jpg")


if __name__ == "__main__":
    unittest.main()
