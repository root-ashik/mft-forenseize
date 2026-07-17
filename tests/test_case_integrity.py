"""Tests for case-level integrity digests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.hashing.case_integrity import (
    build_integrity_from_records,
    merge_integrity_into_case_json,
    read_integrity_from_case_json,
)


class CaseIntegrityTests(unittest.TestCase):
    def test_build_integrity_is_stable_for_sorted_records(self) -> None:
        records = [
            {"id": 2, "path": "b.jpg", "sha256": "b" * 64, "md5": "b" * 32, "size": 20},
            {"id": 1, "path": "a.jpg", "sha256": "a" * 64, "md5": "a" * 32, "size": 10},
        ]
        first = build_integrity_from_records(records)
        second = build_integrity_from_records(list(reversed(records)))
        self.assertEqual(first["case_md5"], second["case_md5"])
        self.assertEqual(first["case_sha1"], second["case_sha1"])
        self.assertEqual(first["evidence_count"], 2)
        self.assertEqual(first["total_bytes"], 30)
        self.assertEqual(len(first["case_md5"]), 32)
        self.assertEqual(len(first["case_sha1"]), 40)

    def test_merge_integrity_into_case_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            case_file = Path(tmp) / "case.json"
            case_file.write_text(json.dumps({"case_number": "demo001"}), encoding="utf-8")
            integrity = {
                "case_md5": "m" * 32,
                "case_sha1": "s" * 40,
                "evidence_count": 3,
                "total_bytes": 100,
                "computed_at": "2026-07-17 12:00:00",
            }
            payload = merge_integrity_into_case_json(case_file, integrity)
            self.assertEqual(payload["integrity"]["case_md5"], "m" * 32)
            loaded = read_integrity_from_case_json(case_file)
            self.assertEqual(loaded["case_sha1"], "s" * 40)


if __name__ == "__main__":
    unittest.main()
