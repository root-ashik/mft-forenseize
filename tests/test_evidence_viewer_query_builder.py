"""Phase 3.3: unit tests for the Evidence Viewer's Qt-free query-building helpers.

These pure functions translate search/filter/sort widget state into
``EvidenceRepository`` kwargs; they're tested directly (without
constructing the QMainWindow) the same way the pre-existing
``detect_file_kind``/``format_json_text`` helpers already are.
"""

import unittest
from datetime import datetime

from ui.evidence_viewer import (
    build_evidence_query_kwargs,
    format_file_size,
    format_results_summary,
    resolve_date_range,
    resolve_sort_order_by,
    scope_label,
)


class ResolveDateRangeTests(unittest.TestCase):
    def test_all_dates_has_no_constraint(self) -> None:
        self.assertEqual(resolve_date_range("All Dates"), (None, None))

    def test_today_starts_at_midnight(self) -> None:
        now = datetime(2026, 7, 6, 15, 30, 0)
        date_from, date_to = resolve_date_range("Today", now=now)
        self.assertEqual(date_from, "2026-07-06 00:00:00")
        self.assertIsNone(date_to)

    def test_last_7_and_30_days_are_relative_to_now(self) -> None:
        now = datetime(2026, 7, 6, 12, 0, 0)
        date_from, _ = resolve_date_range("Last 7 Days", now=now)
        self.assertEqual(date_from, "2026-06-29 12:00:00")
        date_from, _ = resolve_date_range("Last 30 Days", now=now)
        self.assertEqual(date_from, "2026-06-06 12:00:00")


class ResolveSortOrderByTests(unittest.TestCase):
    def test_maps_known_fields_to_columns(self) -> None:
        self.assertEqual(resolve_sort_order_by("Filename", "Ascending"), "filename ASC")
        self.assertEqual(resolve_sort_order_by("Size", "Descending"), "size DESC")
        self.assertEqual(resolve_sort_order_by("Acquired", "Descending"), "acquired_time DESC")

    def test_unknown_field_falls_back_to_acquired_time(self) -> None:
        self.assertEqual(resolve_sort_order_by("Nonsense", "Ascending"), "acquired_time ASC")


class BuildEvidenceQueryKwargsTests(unittest.TestCase):
    def test_defaults_produce_no_filters(self) -> None:
        self.assertEqual(build_evidence_query_kwargs(), {})

    def test_search_text_becomes_query(self) -> None:
        kwargs = build_evidence_query_kwargs(search_text="  photo  ")
        self.assertEqual(kwargs, {"query": "photo"})

    def test_category_filter_and_tree_scope_combine(self) -> None:
        kwargs = build_evidence_query_kwargs(
            category_filter="Images", scope={"scope": "category", "category": "Images"}
        )
        self.assertEqual(kwargs["category"], "Images")

    def test_bookmarked_scope_sets_bookmark_flag(self) -> None:
        kwargs = build_evidence_query_kwargs(scope={"scope": "bookmarked"})
        self.assertEqual(kwargs, {"bookmark_flag": True})

    def test_extension_and_hash_filters(self) -> None:
        kwargs = build_evidence_query_kwargs(extension_filter="pdf", hash_filter="abc123")
        self.assertEqual(kwargs["extension"], "pdf")
        self.assertEqual(kwargs["hash_query"], "abc123")

    def test_date_filter_adds_date_range(self) -> None:
        now = datetime(2026, 7, 6, 12, 0, 0)
        kwargs = build_evidence_query_kwargs(date_filter="Today", now=now)
        self.assertEqual(kwargs["date_column"], "acquired_time")
        self.assertEqual(kwargs["date_from"], "2026-07-06 00:00:00")

    def test_application_filter_uses_category_prefix(self) -> None:
        kwargs = build_evidence_query_kwargs(application_filter="WhatsApp")
        self.assertEqual(kwargs["category_prefix"], "WhatsApp")

    def test_whatsapp_attachments_filter(self) -> None:
        kwargs = build_evidence_query_kwargs(whatsapp_filter="Only Attachments")
        self.assertIn("category_in", kwargs)

    def test_all_filters_combine_simultaneously(self) -> None:
        now = datetime(2026, 7, 6, 12, 0, 0)
        kwargs = build_evidence_query_kwargs(
            search_text="notes",
            category_filter="Documents",
            extension_filter="pdf",
            hash_filter="abc",
            date_filter="Last 7 Days",
            now=now,
        )
        self.assertEqual(
            kwargs,
            {
                "query": "notes",
                "category": "Documents",
                "extension": "pdf",
                "hash_query": "abc",
                "date_column": "acquired_time",
                "date_from": "2026-06-29 12:00:00",
            },
        )

    def test_deleted_scope_ignores_leftover_images_category_filter(self) -> None:
        scope = {"scope": "artifact_category", "artifact_category": "deleted", "status_flags": ["deleted", "recovered"]}
        kwargs = build_evidence_query_kwargs(category_filter="Images", scope=scope)
        self.assertTrue(kwargs.get("deleted_or_recovered"))
        self.assertNotIn("extension_in", kwargs)

    def test_deleted_scope_honours_explicit_file_type_filter(self) -> None:
        scope = {"scope": "artifact_category", "artifact_category": "deleted", "status_flags": ["deleted", "recovered"]}
        kwargs = build_evidence_query_kwargs(file_type_filter="Video", scope=scope)
        self.assertTrue(kwargs.get("deleted_or_recovered"))
        self.assertIn("extension_in", kwargs)
        self.assertIn("mp4", kwargs["extension_in"])


class ScopeLabelAndSummaryTests(unittest.TestCase):
    def test_scope_label_variants(self) -> None:
        self.assertEqual(scope_label({"scope": "all"}), "")
        self.assertEqual(scope_label({"scope": "bookmarked"}), " (bookmarked)")
        self.assertEqual(scope_label({"scope": "category", "category": "Images"}), " in Images")
        self.assertEqual(scope_label(None), "")

    def test_format_results_summary_full_page(self) -> None:
        text = format_results_summary(shown=10, matching_total=10, overall_total=25, scope_text="", page_size=500)
        self.assertEqual(text, "10 items of 25 total")

    def test_format_results_summary_truncated_page(self) -> None:
        text = format_results_summary(shown=500, matching_total=1200, overall_total=1200, scope_text=" in Images", page_size=500)
        self.assertEqual(text, "Page 1/3: showing 500 of 1200 items in Images (page size 500)")

    def test_format_results_summary_singular_item(self) -> None:
        text = format_results_summary(shown=1, matching_total=1, overall_total=1, scope_text="", page_size=500)
        self.assertEqual(text, "1 item of 1 total")


class FormatFileSizeTests(unittest.TestCase):
    def test_bytes_and_kilobytes(self) -> None:
        self.assertEqual(format_file_size(500), "500 B")
        self.assertEqual(format_file_size(2048), "2.0 KB")

    def test_megabytes(self) -> None:
        self.assertEqual(format_file_size(5 * 1024 * 1024), "5.0 MB")


if __name__ == "__main__":
    unittest.main()
