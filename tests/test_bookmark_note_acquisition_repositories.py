import tempfile
import unittest
from pathlib import Path

from database.repositories.acquisition_repository import AcquisitionRepository
from database.repositories.bookmark_repository import BookmarkRepository
from database.repositories.evidence_repository import EvidenceRepository
from database.repositories.note_repository import NoteRepository


def _base_fields(**overrides):
    fields = {
        "case_number": "CASE-BOOKMARK-1",
        "device_uid": "DEVICE-BOOKMARK-1",
        "filename": "photo.jpg",
        "path": "/evidence/photo.jpg",
        "size": 1024,
        "sha256": "a" * 64,
        "md5": "b" * 32,
        "created_time": "2026-01-01 00:00:00",
        "modified_time": "2026-01-01 00:00:00",
        "acquired_time": "2026-01-01 00:00:00",
        "file_type": "jpg",
        "category": "Images",
    }
    fields.update(overrides)
    return fields


class BookmarkRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp_dir.name) / "evidence.db")
        self.addCleanup(self._tmp_dir.cleanup)
        self.evidence_repository = EvidenceRepository(db_path=self.db_path)
        self.bookmark_repository = BookmarkRepository(db_path=self.db_path)

    def test_bookmark_and_unbookmark(self) -> None:
        record = self.evidence_repository.insert(_base_fields())
        self.assertFalse(self.bookmark_repository.is_bookmarked(record["id"]))

        bookmarked = self.bookmark_repository.bookmark(record["id"])
        self.assertEqual(bookmarked["bookmark_flag"], 1)
        self.assertTrue(self.bookmark_repository.is_bookmarked(record["id"]))

        unbookmarked = self.bookmark_repository.bookmark(record["id"], flag=False)
        self.assertEqual(unbookmarked["bookmark_flag"], 0)

    def test_list_bookmarked(self) -> None:
        first = self.evidence_repository.insert(_base_fields())
        self.evidence_repository.insert(_base_fields(filename="doc.pdf", path="/evidence/doc.pdf"))
        self.bookmark_repository.bookmark(first["id"])

        bookmarked = self.bookmark_repository.list_bookmarked(case_number="CASE-BOOKMARK-1")
        self.assertEqual(len(bookmarked), 1)
        self.assertEqual(bookmarked[0]["filename"], "photo.jpg")


class NoteRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp_dir.name) / "evidence.db")
        self.addCleanup(self._tmp_dir.cleanup)
        self.evidence_repository = EvidenceRepository(db_path=self.db_path)
        self.note_repository = NoteRepository(db_path=self.db_path)

    def test_add_and_list_notes(self) -> None:
        record = self.evidence_repository.insert(_base_fields())

        first_note = self.note_repository.add_note(record["id"], "Looks relevant to timeline.", author="examiner1")
        self.assertEqual(first_note["note_text"], "Looks relevant to timeline.")
        self.assertEqual(first_note["author"], "examiner1")

        self.note_repository.add_note(record["id"], "Confirmed hash match against known reference set.")

        notes = self.note_repository.list_notes(record["id"])
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[0]["note_text"], "Looks relevant to timeline.")

    def test_delete_note(self) -> None:
        record = self.evidence_repository.insert(_base_fields())
        note = self.note_repository.add_note(record["id"], "Temporary note")
        self.note_repository.delete_note(note["note_id"])
        self.assertEqual(self.note_repository.list_notes(record["id"]), [])


class AcquisitionRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp_dir.name) / "evidence.db")
        self.addCleanup(self._tmp_dir.cleanup)
        self.acquisition_repository = AcquisitionRepository(db_path=self.db_path)

    def test_record_run_and_update_status(self) -> None:
        run = self.acquisition_repository.record_run("CASE-ACQ-1", "DEVICE-ACQ-1", profile="full_logical")
        self.assertEqual(run["status"], "running")
        self.assertEqual(run["profile"], "full_logical")

        updated = self.acquisition_repository.update_status(
            run["acquisition_id"],
            status="completed",
            completed_at="2026-01-01 01:00:00",
            files_acquired=42,
            total_size=1024000,
            verified_count=42,
            mismatched_count=0,
            missing_count=0,
        )
        self.assertEqual(updated["status"], "completed")
        self.assertEqual(updated["files_acquired"], 42)
        self.assertEqual(updated["verified_count"], 42)

    def test_list_by_case_and_latest_for_device(self) -> None:
        self.acquisition_repository.record_run("CASE-ACQ-2", "DEVICE-ACQ-2", profile="quick", started_at="2026-01-01 00:00:00")
        self.acquisition_repository.record_run("CASE-ACQ-2", "DEVICE-ACQ-2", profile="full_logical", started_at="2026-01-02 00:00:00")

        runs = self.acquisition_repository.list_by_case("CASE-ACQ-2")
        self.assertEqual(len(runs), 2)

        latest = self.acquisition_repository.latest_for_device("CASE-ACQ-2", "DEVICE-ACQ-2")
        self.assertEqual(latest["profile"], "full_logical")


if __name__ == "__main__":
    unittest.main()
