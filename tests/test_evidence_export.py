"""Tests for evidence export helpers."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from core.reporting.evidence_export import export_evidence_csv


class EvidenceExportTests(unittest.TestCase):
    def test_export_evidence_csv_writes_headers_and_rows(self) -> None:
        records = [
            {
                "id": 1,
                "filename": "photo.jpg",
                "category": "Images",
                "extension": "jpg",
                "size": 100,
                "sha256": "a" * 64,
                "md5": "b" * 32,
                "path": "/tmp/photo.jpg",
                "destination_path": "/tmp/photo.jpg",
                "created_time": "2026-07-17",
                "modified_time": "2026-07-17",
                "acquired_time": "2026-07-17",
                "collector_name": "media_collector",
                "integrity_status": "verified",
                "deleted_flag": 0,
                "recovered_flag": 0,
                "bookmark_flag": 0,
                "device_uid": "dev1",
                "case_number": "demo001",
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "export.csv"
            count = export_evidence_csv(records, path)
            self.assertEqual(count, 1)
            rows = list(csv.reader(path.open(encoding="utf-8")))
            self.assertEqual(rows[0][0], "Evidence ID")
            self.assertEqual(rows[1][1], "photo.jpg")
            self.assertEqual(rows[1][5], "a" * 64)
            self.assertEqual(rows[1][6], "b" * 32)


if __name__ == "__main__":
    unittest.main()
