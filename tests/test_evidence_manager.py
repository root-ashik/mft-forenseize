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

    def test_register_file_stores_phase2_chain_of_custody_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "evidence.db"
            manager = EvidenceManager(db_path=str(db_path))
            sample_path = Path(tmp_dir) / "photo.jpg"
            sample_path.write_bytes(b"fake-jpeg-bytes")

            record = manager.register_file(
                "CASE-2",
                "DEVICE-2",
                sample_path,
                sha256="a" * 64,
                md5="b" * 32,
                category="Images",
                source_path="/storage/emulated/0/DCIM/photo.jpg",
                collector_name="media_files",
                acquisition_status="acquired",
            )

            self.assertEqual(record["category"], "Images")
            self.assertEqual(record["source_path"], "/storage/emulated/0/DCIM/photo.jpg")
            self.assertEqual(record["collector_name"], "media_files")
            self.assertEqual(record["acquisition_status"], "acquired")

    def test_register_file_populates_phase3_evidence_database_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "evidence.db"
            manager = EvidenceManager(db_path=str(db_path))
            sample_path = Path(tmp_dir) / "photo.jpg"
            sample_path.write_bytes(b"fake-jpeg-bytes")

            record = manager.register_file(
                "CASE-PHASE3",
                "DEVICE-PHASE3",
                sample_path,
                sha256="a" * 64,
                md5="b" * 32,
                category="Images",
                source_path="/storage/emulated/0/DCIM/photo.jpg",
                collector_name="media_files",
            )

            self.assertEqual(record["extension"], "jpg")
            self.assertEqual(record["artifact_type"], "Image")
            self.assertEqual(record["mime_type"], "image/jpeg")
            self.assertEqual(record["destination_path"], str(sample_path))
            self.assertIsNotNone(record["accessed_time"])
            self.assertEqual(record["bookmark_flag"], 0)
            self.assertEqual(record["deleted_flag"], 0)
            self.assertEqual(record["recovered_flag"], 0)
            # No CaseManager case/device was created for this ad hoc test, so the
            # FK-style lookup should degrade gracefully to None rather than error.
            self.assertIsNone(record["case_id"])
            self.assertIsNone(record["device_id"])

    def test_register_file_without_phase2_metadata_defaults_to_none_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            db_path = Path(tmp_dir) / "evidence.db"
            manager = EvidenceManager(db_path=str(db_path))
            sample_path = Path(tmp_dir) / "legacy.txt"
            sample_path.write_text("legacy call site", encoding="utf-8")

            record = manager.register_file("CASE-3", "DEVICE-3", sample_path)

            self.assertIsNone(record["category"])
            self.assertIsNone(record["source_path"])
            self.assertIsNone(record["collector_name"])
            self.assertEqual(record["acquisition_status"], "acquired")


if __name__ == "__main__":
    unittest.main()
