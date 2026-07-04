import tempfile
import unittest
from pathlib import Path

from core.evidence_manager import EvidenceManager


class EvidenceManagerTests(unittest.TestCase):
    def test_register_file_and_count_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "evidence.db"
            manager = EvidenceManager(db_path=str(db_path))
            sample_path = Path(tmp_dir) / "sample.txt"
            sample_path.write_text("forensic evidence", encoding="utf-8")

            record = manager.register_file("CASE-1", "DEVICE-1", sample_path)

            self.assertEqual(record["case_number"], "CASE-1")
            self.assertEqual(record["device_uid"], "DEVICE-1")
            self.assertEqual(record["filename"], "sample.txt")
            self.assertEqual(manager.get_evidence_count("CASE-1", "DEVICE-1"), 1)
            self.assertEqual(len(manager.get_evidence_by_case("CASE-1")), 1)
            self.assertEqual(len(manager.get_evidence_by_device("CASE-1", "DEVICE-1")), 1)


if __name__ == "__main__":
    unittest.main()
