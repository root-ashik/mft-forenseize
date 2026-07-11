import tempfile
import unittest
from pathlib import Path

from database.repositories.evidence_repository import EvidenceRepository


def _base_fields(**overrides):
    fields = {
        "case_number": "CASE-REPO-1",
        "device_uid": "DEVICE-REPO-1",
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
        "extension": "jpg",
        "artifact_type": "Image",
        "collector_name": "media_files",
        "acquisition_status": "acquired",
    }
    fields.update(overrides)
    return fields


class EvidenceRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self._tmp_dir.name) / "evidence.db"
        self.repository = EvidenceRepository(db_path=str(db_path))
        self.addCleanup(self._tmp_dir.cleanup)

    def test_insert_requires_case_number_and_device_uid(self) -> None:
        with self.assertRaises(ValueError):
            self.repository.insert({"filename": "no-case.txt"})

    def test_insert_and_find_by_id(self) -> None:
        record = self.repository.insert(_base_fields())
        self.assertIsNotNone(record["id"])
        self.assertEqual(record["filename"], "photo.jpg")
        self.assertEqual(record["category"], "Images")
        self.assertEqual(record["bookmark_flag"], 0)

        fetched = self.repository.find_by_id(record["id"])
        self.assertEqual(fetched["sha256"], "a" * 64)

    def test_update_only_touches_provided_columns(self) -> None:
        record = self.repository.insert(_base_fields())
        updated = self.repository.update(record["id"], {"acquisition_status": "verified"})
        self.assertEqual(updated["acquisition_status"], "verified")
        self.assertEqual(updated["filename"], "photo.jpg")

    def test_find_by_case_and_path(self) -> None:
        self.repository.insert(_base_fields())
        found = self.repository.find_by_case_and_path("CASE-REPO-1", "DEVICE-REPO-1", "/evidence/photo.jpg")
        self.assertIsNotNone(found)
        missing = self.repository.find_by_case_and_path("CASE-REPO-1", "DEVICE-REPO-1", "/nope.txt")
        self.assertIsNone(missing)

    def test_search_matches_filename_and_hash(self) -> None:
        self.repository.insert(_base_fields())
        self.repository.insert(_base_fields(filename="notes.txt", path="/evidence/notes.txt", category="Documents", sha256="c" * 64))

        by_name = self.repository.search("photo")
        self.assertEqual(len(by_name), 1)
        self.assertEqual(by_name[0]["filename"], "photo.jpg")

        by_hash = self.repository.search("c" * 64)
        self.assertEqual(len(by_hash), 1)
        self.assertEqual(by_hash[0]["filename"], "notes.txt")

    def test_filter_by_category_and_scope(self) -> None:
        self.repository.insert(_base_fields())
        self.repository.insert(_base_fields(filename="doc.pdf", path="/evidence/doc.pdf", category="Documents", artifact_type="Document"))

        images = self.repository.filter(case_number="CASE-REPO-1", category="Images")
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["filename"], "photo.jpg")

        all_records = self.repository.filter(case_number="CASE-REPO-1", device_uid="DEVICE-REPO-1")
        self.assertEqual(len(all_records), 2)

    def test_filter_by_bookmark_flag(self) -> None:
        record = self.repository.insert(_base_fields())
        self.repository.insert(_base_fields(filename="doc.pdf", path="/evidence/doc.pdf", category="Documents"))
        self.repository.update(record["id"], {"bookmark_flag": 1})

        bookmarked = self.repository.filter(bookmark_flag=True)
        self.assertEqual(len(bookmarked), 1)
        self.assertEqual(bookmarked[0]["filename"], "photo.jpg")

    def test_list_by_category(self) -> None:
        self.repository.insert(_base_fields())
        self.repository.insert(_base_fields(filename="doc.pdf", path="/evidence/doc.pdf", category="Documents"))

        documents = self.repository.list_by_category("Documents", case_number="CASE-REPO-1")
        self.assertEqual(len(documents), 1)
        self.assertEqual(documents[0]["filename"], "doc.pdf")

    def test_count_by_category(self) -> None:
        self.repository.insert(_base_fields())
        self.repository.insert(_base_fields(filename="photo2.jpg", path="/evidence/photo2.jpg"))
        self.repository.insert(_base_fields(filename="doc.pdf", path="/evidence/doc.pdf", category="Documents"))

        counts = self.repository.count_by_category(case_number="CASE-REPO-1")
        self.assertEqual(counts["Images"], 2)
        self.assertEqual(counts["Documents"], 1)

    def test_count(self) -> None:
        self.repository.insert(_base_fields())
        self.repository.insert(_base_fields(filename="doc.pdf", path="/evidence/doc.pdf", category="Documents"))
        self.assertEqual(self.repository.count(case_number="CASE-REPO-1"), 2)
        self.assertEqual(self.repository.count(), 2)


class EvidenceRepositoryPhase33QueryTests(unittest.TestCase):
    """Phase 3.3: search + filter + sort + pagination combined in one query."""

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        db_path = Path(self._tmp_dir.name) / "evidence.db"
        self.repository = EvidenceRepository(db_path=str(db_path))
        self.addCleanup(self._tmp_dir.cleanup)

        for index in range(5):
            self.repository.insert(
                _base_fields(
                    filename=f"file-{index}.jpg",
                    path=f"/evidence/file-{index}.jpg",
                    size=100 * (index + 1),
                    sha256=f"{index}" * 64,
                    md5=f"{index}" * 32,
                    created_time=f"2026-01-0{index + 1} 00:00:00",
                    modified_time=f"2026-01-0{index + 1} 00:00:00",
                    acquired_time=f"2026-01-0{index + 1} 00:00:00",
                )
            )
        self.repository.insert(
            _base_fields(
                filename="report.pdf",
                path="/evidence/report.pdf",
                category="Documents",
                extension="pdf",
                sha256="f" * 64,
                md5="e" * 32,
                acquired_time="2026-02-01 00:00:00",
            )
        )

    def test_filter_query_combines_with_category_and_extension(self) -> None:
        results = self.repository.filter(case_number="CASE-REPO-1", query="file", category="Images")
        self.assertEqual(len(results), 5)

        results = self.repository.filter(case_number="CASE-REPO-1", extension="pdf")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["filename"], "report.pdf")

    def test_filter_hash_query_matches_sha256_or_md5(self) -> None:
        results = self.repository.filter(case_number="CASE-REPO-1", hash_query="f" * 64)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["filename"], "report.pdf")

    def test_filter_date_range_is_inclusive(self) -> None:
        results = self.repository.filter(
            case_number="CASE-REPO-1",
            date_column="acquired_time",
            date_from="2026-01-03 00:00:00",
            date_to="2026-01-05 00:00:00",
        )
        filenames = sorted(record["filename"] for record in results)
        self.assertEqual(filenames, ["file-2.jpg", "file-3.jpg", "file-4.jpg"])

    def test_filter_order_by_is_validated_against_whitelist(self) -> None:
        ascending = self.repository.filter(case_number="CASE-REPO-1", category="Images", order_by="size ASC")
        sizes = [record["size"] for record in ascending]
        self.assertEqual(sizes, sorted(sizes))

        # An unrecognized/unsafe column falls back to the default sort
        # instead of raising or being interpolated into SQL unchecked.
        fallback = self.repository.filter(case_number="CASE-REPO-1", order_by="filename; DROP TABLE evidence")
        self.assertEqual(len(fallback), 6)

    def test_filter_limit_and_offset_page_through_results(self) -> None:
        first_page = self.repository.filter(case_number="CASE-REPO-1", category="Images", order_by="filename ASC", limit=2, offset=0)
        second_page = self.repository.filter(case_number="CASE-REPO-1", category="Images", order_by="filename ASC", limit=2, offset=2)
        self.assertEqual([record["filename"] for record in first_page], ["file-0.jpg", "file-1.jpg"])
        self.assertEqual([record["filename"] for record in second_page], ["file-2.jpg", "file-3.jpg"])

    def test_count_matches_filter_kwargs_for_pagination_totals(self) -> None:
        total = self.repository.count(case_number="CASE-REPO-1", category="Images")
        matching = self.repository.filter(case_number="CASE-REPO-1", category="Images", limit=2)
        self.assertEqual(total, 5)
        self.assertEqual(len(matching), 2)

    def test_list_distinct_device_uids(self) -> None:
        self.repository.insert(_base_fields(filename="other-device.jpg", path="/other/x.jpg", device_uid="DEVICE-REPO-2"))
        device_uids = self.repository.list_distinct_device_uids("CASE-REPO-1")
        self.assertEqual(device_uids, ["DEVICE-REPO-1", "DEVICE-REPO-2"])


if __name__ == "__main__":
    unittest.main()
