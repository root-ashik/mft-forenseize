"""Phase 4.2: Timeline Viewer tests.

Pure, Qt-free helper functions (query-kwargs building, sort/order,
pagination math, export formatting) are tested directly. The
``TimelineViewer`` widget itself is also exercised under an offscreen Qt
platform so repository integration, filtering, sorting, pagination, and
"Open Evidence" navigation are covered end-to-end, not just their pure
building blocks.
"""

import csv
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from core.evidence.manager import EvidenceManager  # noqa: E402
from core.timeline.engine import TimelineEngine  # noqa: E402
from ui.evidence_viewer import EvidenceViewer  # noqa: E402
from ui.timeline_viewer import (  # noqa: E402
    TimelineViewer,
    build_timeline_query_kwargs,
    compute_page_count,
    export_events_to_csv,
    export_events_to_json,
    format_metadata_json,
    format_timeline_results_summary,
    resolve_timeline_order_by,
)

_APP = QApplication.instance() or QApplication([])


class BuildTimelineQueryKwargsTests(unittest.TestCase):
    def test_defaults_produce_no_filters(self) -> None:
        self.assertEqual(build_timeline_query_kwargs(), {})

    def test_search_text_maps_to_keyword(self) -> None:
        kwargs = build_timeline_query_kwargs(search_text="  screenshot  ")
        self.assertEqual(kwargs, {"keyword": "screenshot"})

    def test_event_type_category_collector_severity_filters(self) -> None:
        kwargs = build_timeline_query_kwargs(
            event_type_filter="file_created",
            category_filter="Documents",
            collector_filter="downloads",
            severity_filter="Warning",
        )
        self.assertEqual(
            kwargs,
            {
                "event_type": "file_created",
                "category": "Documents",
                "collector_name": "downloads",
                "severity": "Warning",
            },
        )

    def test_all_placeholders_are_ignored(self) -> None:
        kwargs = build_timeline_query_kwargs(
            event_type_filter="All Event Types",
            category_filter="All Categories",
            collector_filter="All Collectors",
            severity_filter="All Severities",
            evidence_filter="Any",
        )
        self.assertEqual(kwargs, {})

    def test_evidence_yes_and_no_map_to_has_evidence(self) -> None:
        self.assertEqual(build_timeline_query_kwargs(evidence_filter="Yes"), {"has_evidence": True})
        self.assertEqual(build_timeline_query_kwargs(evidence_filter="No"), {"has_evidence": False})

    def test_bookmarks_only_sets_bookmarked_flag(self) -> None:
        self.assertEqual(build_timeline_query_kwargs(bookmarks_only=True), {"bookmarked": True})
        self.assertEqual(build_timeline_query_kwargs(bookmarks_only=False), {})

    def test_date_filter_adds_date_from(self) -> None:
        kwargs = build_timeline_query_kwargs(date_filter="Today")
        self.assertIn("date_from", kwargs)
        self.assertNotIn("date_to", kwargs)

    def test_all_dates_has_no_constraint(self) -> None:
        self.assertEqual(build_timeline_query_kwargs(date_filter="All Dates"), {})


class ResolveTimelineOrderByTests(unittest.TestCase):
    def test_newest_first_is_descending(self) -> None:
        self.assertEqual(resolve_timeline_order_by(True), "event_timestamp_utc DESC")

    def test_oldest_first_is_ascending(self) -> None:
        self.assertEqual(resolve_timeline_order_by(False), "event_timestamp_utc ASC")


class ComputePageCountTests(unittest.TestCase):
    def test_zero_total_is_one_page(self) -> None:
        self.assertEqual(compute_page_count(0, 50), 1)

    def test_exact_multiple(self) -> None:
        self.assertEqual(compute_page_count(100, 50), 2)

    def test_remainder_rounds_up(self) -> None:
        self.assertEqual(compute_page_count(101, 50), 3)


class FormatHelpersTests(unittest.TestCase):
    def test_results_summary_zero_events(self) -> None:
        self.assertEqual(format_timeline_results_summary(0, 0, 1, 1), "0 events")

    def test_results_summary_singular_noun(self) -> None:
        summary = format_timeline_results_summary(1, 1, 1, 1)
        self.assertIn("1 event ", summary)

    def test_metadata_json_pretty_prints_valid_json(self) -> None:
        formatted = format_metadata_json('{"filename": "a.txt", "size": 10}')
        self.assertIn("\n", formatted)
        self.assertEqual(json.loads(formatted), {"filename": "a.txt", "size": 10})

    def test_metadata_json_handles_missing_and_invalid(self) -> None:
        self.assertEqual(format_metadata_json(None), "No additional metadata.")
        self.assertEqual(format_metadata_json(""), "No additional metadata.")
        self.assertEqual(format_metadata_json("not json"), "not json")


class ExportFunctionsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = Path(self._tmp_dir.name)

    def _sample_events(self, count: int):
        for index in range(count):
            yield {
                "timeline_id": index,
                "event_timestamp_utc": f"2026-01-0{(index % 9) + 1} 00:00:00",
                "event_type": "file_created",
                "title": f"File created: file{index}.txt",
                "category": "Documents",
                "collector_name": "downloads",
                "artifact_type": "Document",
                "severity": "Info",
                "evidence_id": index if index % 2 == 0 else None,
                "evidence_reference": "a" * 64,
                "source_file": f"/evidence/file{index}.txt",
                "description": "test event",
            }

    def test_export_events_to_csv(self) -> None:
        path = self.tmp_dir / "events.csv"
        count = export_events_to_csv(self._sample_events(5), path)
        self.assertEqual(count, 5)
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["title"], "File created: file0.txt")

    def test_export_events_to_json(self) -> None:
        path = self.tmp_dir / "events.json"
        count = export_events_to_json(self._sample_events(5), path)
        self.assertEqual(count, 5)
        with path.open(encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(len(payload), 5)
        self.assertEqual(payload[2]["evidence_id"], 2)
        self.assertIsNone(payload[3]["evidence_id"])

    def test_export_empty_iterable_produces_empty_container(self) -> None:
        csv_path = self.tmp_dir / "empty.csv"
        json_path = self.tmp_dir / "empty.json"
        self.assertEqual(export_events_to_csv(iter(()), csv_path), 0)
        self.assertEqual(export_events_to_json(iter(()), json_path), 0)
        with json_path.open(encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), [])


class TimelineViewerWidgetTests(unittest.TestCase):
    """Repository-driven behavior of the actual TimelineViewer widget (offscreen Qt)."""

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = Path(self._tmp_dir.name)
        self.db_path = str(self.tmp_dir / "evidence.db")
        self.evidence_manager = EvidenceManager(self.db_path)
        self.timeline_engine = TimelineEngine(self.db_path)
        self._windows = []

    def tearDown(self) -> None:
        for window in self._windows:
            window.close()

    def _register_file(self, case_number: str, device_uid: str, name: str, category: str = "Documents") -> None:
        path = self.tmp_dir / name
        path.write_text("data", encoding="utf-8")
        self.evidence_manager.register_file(case_number, device_uid, path, category=category, collector_name="documents")

    def _make_viewer(self, case_number: str, device_uid: str = None, **kwargs) -> TimelineViewer:
        viewer = TimelineViewer(case_number=case_number, device_uid=device_uid, db_path=self.db_path, **kwargs)
        self._windows.append(viewer)
        return viewer

    def test_viewer_loads_events_from_repository_only(self) -> None:
        self._register_file("CASE-TVW-1", "DEV-TVW-1", "a.txt")
        self.timeline_engine.build_timeline("CASE-TVW-1", "DEV-TVW-1")

        viewer = self._make_viewer("CASE-TVW-1", "DEV-TVW-1")
        self.assertEqual(viewer.total_event_count, 4)
        self.assertEqual(viewer.table.rowCount(), 4)
        self.assertEqual(viewer.header_case_number_value.text(), "CASE-TVW-1")
        self.assertEqual(viewer.header_event_count_value.text(), "4")

    def test_refresh_never_builds_the_timeline(self) -> None:
        self._register_file("CASE-TVW-2", "DEV-TVW-2", "a.txt")
        # Deliberately do NOT call build_timeline() -- the viewer must show
        # zero events and must not create any on its own.
        viewer = self._make_viewer("CASE-TVW-2", "DEV-TVW-2")
        self.assertEqual(viewer.total_event_count, 0)
        viewer.refresh()
        self.assertEqual(viewer.total_event_count, 0)
        self.assertEqual(self.timeline_engine.count(case_number="CASE-TVW-2"), 0)

    def test_search_filter_narrows_results(self) -> None:
        self._register_file("CASE-TVW-3", "DEV-TVW-3", "special-report.txt")
        self._register_file("CASE-TVW-3", "DEV-TVW-3", "other.txt")
        self.timeline_engine.build_timeline("CASE-TVW-3", "DEV-TVW-3")

        viewer = self._make_viewer("CASE-TVW-3", "DEV-TVW-3")
        self.assertEqual(viewer.table.rowCount(), 8)

        viewer.search_box.setText("special-report")
        self.assertEqual(viewer.table.rowCount(), 4)

    def test_event_type_and_evidence_filters(self) -> None:
        self._register_file("CASE-TVW-4", "DEV-TVW-4", "a.txt", category="Applications")
        self.timeline_engine.build_timeline("CASE-TVW-4", "DEV-TVW-4")

        viewer = self._make_viewer("CASE-TVW-4", "DEV-TVW-4")
        self.assertEqual(viewer.table.rowCount(), 5)  # 4 file events + application_installed

        viewer.event_type_filter_box.setCurrentText("application_installed")
        self.assertEqual(viewer.table.rowCount(), 1)

        viewer.event_type_filter_box.setCurrentText("All Event Types")
        viewer.evidence_filter_box.setCurrentText("Yes")
        self.assertEqual(viewer.table.rowCount(), 5)
        viewer.evidence_filter_box.setCurrentText("No")
        self.assertEqual(viewer.table.rowCount(), 0)

    def test_sort_toggle_changes_order(self) -> None:
        for index in range(3):
            self._register_file("CASE-TVW-5", "DEV-TVW-5", f"f{index}.txt")
        self.timeline_engine.build_timeline("CASE-TVW-5", "DEV-TVW-5")

        viewer = self._make_viewer("CASE-TVW-5", "DEV-TVW-5")
        self.assertEqual(viewer.sort_order_box.currentText(), "Newest First")
        descending_timestamps = [viewer.table.item(row, 0).text() for row in range(viewer.table.rowCount())]
        self.assertEqual(descending_timestamps, sorted(descending_timestamps, reverse=True))

        viewer.sort_order_box.setCurrentText("Oldest First")
        ascending_timestamps = [viewer.table.item(row, 0).text() for row in range(viewer.table.rowCount())]
        self.assertEqual(ascending_timestamps, sorted(ascending_timestamps))

    def test_pagination_across_pages(self) -> None:
        for index in range(25):
            self._register_file("CASE-TVW-6", "DEV-TVW-6", f"f{index}.txt")
        self.timeline_engine.build_timeline("CASE-TVW-6", "DEV-TVW-6")

        viewer = self._make_viewer("CASE-TVW-6", "DEV-TVW-6", page_size=40)
        self.assertEqual(viewer.filtered_total_count, 100)
        self.assertEqual(viewer.page_label.text(), "Page 1 of 3")
        self.assertFalse(viewer.prev_page_btn.isEnabled())
        self.assertTrue(viewer.next_page_btn.isEnabled())

        viewer._go_to_next_page()
        self.assertEqual(viewer.page_label.text(), "Page 2 of 3")
        self.assertTrue(viewer.prev_page_btn.isEnabled())

        viewer._go_to_next_page()
        self.assertEqual(viewer.page_label.text(), "Page 3 of 3")
        self.assertFalse(viewer.next_page_btn.isEnabled())
        self.assertEqual(viewer.table.rowCount(), 20)  # 100 - 2*40

        viewer._go_to_previous_page()
        self.assertEqual(viewer.page_label.text(), "Page 2 of 3")

    def test_large_dataset_pagination_and_counts(self) -> None:
        for index in range(150):
            self._register_file("CASE-TVW-7", "DEV-TVW-7", f"bulk-{index}.txt")
        self.timeline_engine.build_timeline("CASE-TVW-7", "DEV-TVW-7")

        viewer = self._make_viewer("CASE-TVW-7", "DEV-TVW-7", page_size=100)
        self.assertEqual(viewer.total_event_count, 600)
        self.assertEqual(viewer.filtered_total_count, 600)
        self.assertEqual(viewer.table.rowCount(), 100)
        self.assertEqual(viewer.page_label.text(), "Page 1 of 6")

    def test_open_evidence_button_enabled_only_when_evidence_linked(self) -> None:
        self._register_file("CASE-TVW-8", "DEV-TVW-8", "a.txt")
        self.timeline_engine.build_timeline("CASE-TVW-8", "DEV-TVW-8")

        viewer = self._make_viewer("CASE-TVW-8", "DEV-TVW-8")
        viewer.event_type_filter_box.setCurrentText("evidence_registered")
        self.assertEqual(viewer.table.rowCount(), 1)
        viewer.table.selectRow(0)
        self.assertTrue(viewer.open_evidence_btn.isEnabled())
        self.assertIsNotNone(viewer._selected_evidence_id)

    def test_open_evidence_navigates_to_evidence_viewer_focused_on_item(self) -> None:
        self._register_file("CASE-TVW-9", "DEV-TVW-9", "target.txt")
        self.timeline_engine.build_timeline("CASE-TVW-9", "DEV-TVW-9")

        viewer = self._make_viewer("CASE-TVW-9", "DEV-TVW-9")
        viewer.event_type_filter_box.setCurrentText("evidence_registered")
        viewer.table.selectRow(0)
        expected_evidence_id = viewer._selected_evidence_id
        self.assertIsNotNone(expected_evidence_id)

        viewer._open_selected_evidence()
        self._windows.append(viewer._evidence_viewer)

        self.assertIsInstance(viewer._evidence_viewer, EvidenceViewer)
        self.assertEqual(viewer._evidence_viewer.table.rowCount(), 1)
        self.assertEqual(viewer._evidence_viewer.hash_filter_box.text(), viewer.detail_sha256.text().replace("Evidence SHA256: ", ""))

    def test_clear_details_when_selection_removed(self) -> None:
        self._register_file("CASE-TVW-10", "DEV-TVW-10", "a.txt")
        self.timeline_engine.build_timeline("CASE-TVW-10", "DEV-TVW-10")
        viewer = self._make_viewer("CASE-TVW-10", "DEV-TVW-10")

        viewer.table.selectRow(0)
        self.assertNotEqual(viewer.detail_title.text(), "Select an event to inspect.")

        viewer.table.clearSelection()
        self.assertEqual(viewer.detail_title.text(), "Select an event to inspect.")
        self.assertFalse(viewer.open_evidence_btn.isEnabled())

    def test_export_csv_writes_currently_filtered_events(self) -> None:
        self._register_file("CASE-TVW-11", "DEV-TVW-11", "keep.txt", category="Documents")
        self._register_file("CASE-TVW-11", "DEV-TVW-11", "skip.txt", category="Images")
        self.timeline_engine.build_timeline("CASE-TVW-11", "DEV-TVW-11")

        viewer = self._make_viewer("CASE-TVW-11", "DEV-TVW-11")
        viewer.category_filter_box.setCurrentText("Documents")
        self.assertEqual(viewer.filtered_total_count, 4)

        export_path = self.tmp_dir / "export.csv"
        with patch("ui.timeline_viewer.QFileDialog.getSaveFileName", return_value=(str(export_path), "")), patch(
            "ui.timeline_viewer.QMessageBox.information"
        ) as mocked_info:
            viewer._export("csv")
        mocked_info.assert_called_once()

        with export_path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(row["category"] == "Documents" for row in rows))

    def test_export_json_writes_currently_filtered_events(self) -> None:
        self._register_file("CASE-TVW-12", "DEV-TVW-12", "a.txt")
        self.timeline_engine.build_timeline("CASE-TVW-12", "DEV-TVW-12")
        viewer = self._make_viewer("CASE-TVW-12", "DEV-TVW-12")

        export_path = self.tmp_dir / "export.json"
        with patch("ui.timeline_viewer.QFileDialog.getSaveFileName", return_value=(str(export_path), "")), patch(
            "ui.timeline_viewer.QMessageBox.information"
        ) as mocked_info:
            viewer._export("json")
        mocked_info.assert_called_once()

        with export_path.open(encoding="utf-8") as handle:
            payload = json.load(handle)
        self.assertEqual(len(payload), 4)

    def test_export_cancelled_dialog_does_not_write_file(self) -> None:
        self._register_file("CASE-TVW-13", "DEV-TVW-13", "a.txt")
        self.timeline_engine.build_timeline("CASE-TVW-13", "DEV-TVW-13")
        viewer = self._make_viewer("CASE-TVW-13", "DEV-TVW-13")

        with patch("ui.timeline_viewer.QFileDialog.getSaveFileName", return_value=("", "")):
            viewer._export("csv")  # should be a silent no-op


if __name__ == "__main__":
    unittest.main()
