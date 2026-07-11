import tempfile
import unittest
from pathlib import Path

from database.repositories.timeline_bookmark_repository import TimelineBookmarkRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.timeline_source_repository import TimelineSourceRepository


def _base_fields(**overrides):
    fields = {
        "case_number": "CASE-TL-1",
        "device_uid": "DEVICE-TL-1",
        "event_timestamp_utc": "2026-01-01 00:00:00",
        "source": "test_source",
        "collector_name": "downloads",
        "category": "Documents",
        "event_type": "file_created",
        "title": "File created: notes.txt",
        "description": "notes.txt was created.",
        "severity": "Info",
        "dedup_key": "evidence:1:file_created",
        "created_at": "2026-01-01 00:00:01",
    }
    fields.update(overrides)
    return fields


class TimelineRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp_dir.name) / "evidence.db")
        self.repository = TimelineRepository(db_path=self.db_path)
        self.addCleanup(self._tmp_dir.cleanup)

    def test_insert_requires_case_device_and_dedup_key(self) -> None:
        with self.assertRaises(ValueError):
            self.repository.insert_event({"title": "no case"})
        with self.assertRaises(ValueError):
            self.repository.insert_event({"case_number": "C", "device_uid": "D"})

    def test_insert_and_find_by_id(self) -> None:
        record = self.repository.insert_event(_base_fields())
        self.assertIsNotNone(record["timeline_id"])
        self.assertEqual(record["title"], "File created: notes.txt")
        self.assertEqual(record["severity"], "Info")

        fetched = self.repository.find_by_id(record["timeline_id"])
        self.assertEqual(fetched["dedup_key"], "evidence:1:file_created")

    def test_duplicate_dedup_key_is_ignored_on_insert(self) -> None:
        first = self.repository.insert_event(_base_fields())
        second = self.repository.insert_event(_base_fields())
        self.assertIsNotNone(first)
        self.assertIsNone(second, "inserting the same dedup_key twice must not create a duplicate row")
        self.assertEqual(self.repository.count(case_number="CASE-TL-1"), 1)

    def test_bulk_insert_events_counts_only_new_rows(self) -> None:
        events = [
            _base_fields(dedup_key="evidence:1:file_created", title="a"),
            _base_fields(dedup_key="evidence:1:file_modified", title="b", event_type="file_modified"),
        ]
        inserted = self.repository.bulk_insert_events(events)
        self.assertEqual(inserted, 2)

        # Re-inserting the same two plus one new one: only the new one should count.
        events_with_one_new = events + [_base_fields(dedup_key="evidence:2:file_created", title="c")]
        inserted_again = self.repository.bulk_insert_events(events_with_one_new)
        self.assertEqual(inserted_again, 1)
        self.assertEqual(self.repository.count(case_number="CASE-TL-1"), 3)

    def test_find_by_dedup_key(self) -> None:
        self.repository.insert_event(_base_fields())
        found = self.repository.find_by_dedup_key("evidence:1:file_created")
        self.assertIsNotNone(found)
        self.assertIsNone(self.repository.find_by_dedup_key("nope"))

    def test_filter_by_category_collector_event_type_and_severity(self) -> None:
        self.repository.insert_event(_base_fields(dedup_key="k1", category="Documents", collector_name="downloads", event_type="file_created"))
        self.repository.insert_event(_base_fields(dedup_key="k2", category="Images", collector_name="media_files", event_type="file_modified", severity="Warning"))

        self.assertEqual(len(self.repository.filter(case_number="CASE-TL-1", category="Documents")), 1)
        self.assertEqual(len(self.repository.filter(case_number="CASE-TL-1", collector_name="media_files")), 1)
        self.assertEqual(len(self.repository.filter(case_number="CASE-TL-1", event_type="file_modified")), 1)
        self.assertEqual(len(self.repository.filter(case_number="CASE-TL-1", severity="Warning")), 1)

    def test_filter_by_evidence_device_and_case_id(self) -> None:
        self.repository.insert_event(_base_fields(dedup_key="k1", evidence_id=42, case_id=7, device_id=9))
        self.repository.insert_event(_base_fields(dedup_key="k2", evidence_id=43, case_id=7, device_id=9))

        self.assertEqual(len(self.repository.filter(evidence_id=42)), 1)
        self.assertEqual(len(self.repository.filter(case_id=7)), 2)
        self.assertEqual(len(self.repository.filter(device_id=9)), 2)

    def test_filter_keyword_matches_title_and_description(self) -> None:
        self.repository.insert_event(_base_fields(dedup_key="k1", title="Screenshot captured", description="A screenshot"))
        self.repository.insert_event(_base_fields(dedup_key="k2", title="Contacts export", description="contacts.txt"))

        self.assertEqual(len(self.repository.filter(keyword="screenshot")), 1)
        self.assertEqual(len(self.repository.filter(keyword="contacts")), 1)
        self.assertEqual(len(self.repository.filter(keyword="nonexistent")), 0)

    def test_filter_date_range_is_inclusive(self) -> None:
        for day in range(1, 6):
            self.repository.insert_event(
                _base_fields(dedup_key=f"k{day}", event_timestamp_utc=f"2026-01-0{day} 00:00:00")
            )

        results = self.repository.filter(
            case_number="CASE-TL-1",
            date_from="2026-01-02 00:00:00",
            date_to="2026-01-04 00:00:00",
        )
        self.assertEqual(len(results), 3)

    def test_filter_order_by_is_validated_against_whitelist(self) -> None:
        self.repository.insert_event(_base_fields(dedup_key="k1", event_timestamp_utc="2026-01-03 00:00:00"))
        self.repository.insert_event(_base_fields(dedup_key="k2", event_timestamp_utc="2026-01-01 00:00:00"))
        self.repository.insert_event(_base_fields(dedup_key="k3", event_timestamp_utc="2026-01-02 00:00:00"))

        ascending = self.repository.filter(case_number="CASE-TL-1", order_by="event_timestamp_utc ASC")
        timestamps = [record["event_timestamp_utc"] for record in ascending]
        self.assertEqual(timestamps, sorted(timestamps))

        # Unsafe/unknown column falls back to the default order instead of
        # raising or being interpolated into SQL unchecked.
        fallback = self.repository.filter(case_number="CASE-TL-1", order_by="title; DROP TABLE timeline_events")
        self.assertEqual(len(fallback), 3)

    def test_filter_limit_and_offset_page_through_results(self) -> None:
        for index in range(5):
            self.repository.insert_event(
                _base_fields(dedup_key=f"page-{index}", event_timestamp_utc=f"2026-01-0{index + 1} 00:00:00")
            )

        first_page = self.repository.filter(case_number="CASE-TL-1", order_by="event_timestamp_utc ASC", limit=2, offset=0)
        second_page = self.repository.filter(case_number="CASE-TL-1", order_by="event_timestamp_utc ASC", limit=2, offset=2)
        self.assertEqual([r["dedup_key"] for r in first_page], ["page-0", "page-1"])
        self.assertEqual([r["dedup_key"] for r in second_page], ["page-2", "page-3"])

    def test_count_matches_filter_kwargs(self) -> None:
        self.repository.insert_event(_base_fields(dedup_key="k1", category="Documents"))
        self.repository.insert_event(_base_fields(dedup_key="k2", category="Images"))
        self.assertEqual(self.repository.count(case_number="CASE-TL-1"), 2)
        self.assertEqual(self.repository.count(case_number="CASE-TL-1", category="Images"), 1)

    def test_bookmarked_filter_integrates_with_bookmark_repository(self) -> None:
        first = self.repository.insert_event(_base_fields(dedup_key="k1"))
        self.repository.insert_event(_base_fields(dedup_key="k2"))

        bookmark_repository = TimelineBookmarkRepository(db_path=self.db_path)
        bookmark_repository.bookmark(first["timeline_id"], note="follow up")

        bookmarked = self.repository.filter(case_number="CASE-TL-1", bookmarked=True)
        self.assertEqual(len(bookmarked), 1)
        self.assertEqual(bookmarked[0]["timeline_id"], first["timeline_id"])

        bookmark_repository.unbookmark(first["timeline_id"])
        self.assertEqual(len(self.repository.filter(case_number="CASE-TL-1", bookmarked=True)), 0)


class TimelineSourceRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self._tmp_dir.name) / "evidence.db")
        self.repository = TimelineSourceRepository(db_path=self.db_path)
        self.addCleanup(self._tmp_dir.cleanup)

    def test_get_watermark_is_none_before_first_build(self) -> None:
        self.assertIsNone(self.repository.get_watermark("CASE-1", "DEV-1", "evidence_file_events"))

    def test_update_watermark_creates_then_updates(self) -> None:
        first = self.repository.update_watermark("CASE-1", "DEV-1", "evidence_file_events", last_cursor="5", events_generated_delta=4)
        self.assertEqual(first["last_cursor"], "5")
        self.assertEqual(first["events_generated"], 4)

        second = self.repository.update_watermark("CASE-1", "DEV-1", "evidence_file_events", last_cursor="9", events_generated_delta=2)
        self.assertEqual(second["last_cursor"], "9")
        self.assertEqual(second["events_generated"], 6, "events_generated must accumulate, not reset, across builds")


if __name__ == "__main__":
    unittest.main()
