"""Phase 4.1: Timeline Engine tests -- builder, sources, incremental rebuild, engine facade."""

import shutil
import tempfile
import unittest
from pathlib import Path

from core.evidence.manager import EvidenceManager
from core.timeline.builder import TimelineBuilder
from core.timeline.engine import TimelineEngine
from database.case_manager import case_manager
from database.mft_database import get_db
from database.repositories.acquisition_repository import AcquisitionRepository
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.timeline_source_repository import TimelineSourceRepository


class TimelineBuilderEvidenceSourceTests(unittest.TestCase):
    """EvidenceFileEventsSource, driven through TimelineBuilder, on an isolated database."""

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = Path(self._tmp_dir.name)
        self.db_path = str(self.tmp_dir / "evidence.db")
        self.evidence_manager = EvidenceManager(self.db_path)
        self.builder = TimelineBuilder(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)

    def _register_file(self, name: str, category: str = "Documents", collector: str = "documents") -> Path:
        path = self.tmp_dir / name
        path.write_text(f"content for {name}", encoding="utf-8")
        self.evidence_manager.register_file(
            "CASE-BUILD-1", "DEVICE-BUILD-1", path, category=category, collector_name=collector, acquisition_status="acquired"
        )
        return path

    def test_generates_four_file_lifecycle_events_per_evidence_row(self) -> None:
        self._register_file("notes.txt")
        result = self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")

        self.assertEqual(result["new_events"], 4)
        events = self.timeline_repository.filter(case_number="CASE-BUILD-1", device_uid="DEVICE-BUILD-1")
        event_types = sorted(event["event_type"] for event in events)
        self.assertEqual(event_types, ["evidence_registered", "file_accessed", "file_created", "file_modified"])

    def test_application_category_gets_an_extra_installed_event(self) -> None:
        self._register_file("app.apk", category="Applications", collector="applications")
        result = self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")

        self.assertEqual(result["new_events"], 5)
        events = self.timeline_repository.filter(case_number="CASE-BUILD-1", device_uid="DEVICE-BUILD-1", event_type="application_installed")
        self.assertEqual(len(events), 1)

    def test_event_fields_carry_evidence_metadata(self) -> None:
        self._register_file("report.pdf", category="Documents", collector="documents")
        self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")

        record = self.timeline_repository.filter(
            case_number="CASE-BUILD-1", device_uid="DEVICE-BUILD-1", event_type="evidence_registered"
        )[0]
        self.assertEqual(record["category"], "Documents")
        self.assertEqual(record["collector_name"], "documents")
        self.assertIsNotNone(record["evidence_id"])
        self.assertIsNotNone(record["evidence_reference"])  # sha256
        self.assertEqual(len(record["evidence_reference"]), 64)
        self.assertIn("report.pdf", record["title"])

    def test_incremental_rebuild_only_processes_new_evidence(self) -> None:
        self._register_file("first.txt")
        first_result = self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")
        self.assertEqual(first_result["new_events"], 4)

        # Rebuilding immediately with no new evidence must do nothing.
        second_result = self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")
        self.assertEqual(second_result["new_events"], 0)
        self.assertEqual(second_result["sources"]["evidence_file_events"]["generated"], 0)

        # A newly-acquired file after the fact must be picked up incrementally.
        self._register_file("second.txt")
        third_result = self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")
        self.assertEqual(third_result["new_events"], 4)

        total = self.timeline_repository.count(case_number="CASE-BUILD-1", device_uid="DEVICE-BUILD-1")
        self.assertEqual(total, 8)

    def test_duplicate_prevention_survives_a_watermark_reset(self) -> None:
        """Even if the incremental cursor were rolled back, dedup_key must stop duplicate rows."""
        self._register_file("only.txt")
        self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")
        self.assertEqual(self.timeline_repository.count(case_number="CASE-BUILD-1"), 4)

        source_repository = TimelineSourceRepository(self.db_path)
        source_repository.update_watermark("CASE-BUILD-1", "DEVICE-BUILD-1", "evidence_file_events", last_cursor="0")

        result = self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")
        self.assertEqual(result["new_events"], 0, "dedup_key must block re-insertion even after the cursor is rewound")
        self.assertEqual(self.timeline_repository.count(case_number="CASE-BUILD-1"), 4)

    def test_event_ordering_is_chronological(self) -> None:
        for index in range(3):
            self._register_file(f"file-{index}.txt")
        self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")

        events = self.timeline_repository.filter(
            case_number="CASE-BUILD-1", device_uid="DEVICE-BUILD-1", order_by="event_timestamp_utc ASC"
        )
        timestamps = [event["event_timestamp_utc"] for event in events]
        self.assertEqual(timestamps, sorted(timestamps))

    def test_large_dataset_simulation_with_pagination(self) -> None:
        for index in range(150):
            self._register_file(f"bulk-{index}.txt")
        result = self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")

        self.assertEqual(result["new_events"], 150 * 4)
        total = self.timeline_repository.count(case_number="CASE-BUILD-1", device_uid="DEVICE-BUILD-1")
        self.assertEqual(total, 600)

        page = self.timeline_repository.filter(
            case_number="CASE-BUILD-1", device_uid="DEVICE-BUILD-1", order_by="timeline_id ASC", limit=50, offset=100
        )
        self.assertEqual(len(page), 50)

        # A second full build over the same (unchanged) evidence set must
        # not add anything -- the whole point of the incremental cursor.
        rebuild = self.builder.build("CASE-BUILD-1", "DEVICE-BUILD-1")
        self.assertEqual(rebuild["new_events"], 0)
        self.assertEqual(self.timeline_repository.count(case_number="CASE-BUILD-1", device_uid="DEVICE-BUILD-1"), 600)


class TimelineBuilderAcquisitionSourceTests(unittest.TestCase):
    """AcquisitionLifecycleEventsSource, driven through TimelineBuilder."""

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.db_path = str(Path(self._tmp_dir.name) / "evidence.db")
        self.acquisition_repository = AcquisitionRepository(self.db_path)
        self.builder = TimelineBuilder(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)

    def test_running_acquisition_only_generates_started_event(self) -> None:
        self.acquisition_repository.record_run("CASE-ACQ-TL-1", "DEVICE-ACQ-TL-1", profile="full_logical", status="running")
        result = self.builder.build("CASE-ACQ-TL-1", "DEVICE-ACQ-TL-1")

        self.assertEqual(result["new_events"], 1)
        events = self.timeline_repository.filter(case_number="CASE-ACQ-TL-1", device_uid="DEVICE-ACQ-TL-1")
        self.assertEqual(events[0]["event_type"], "acquisition_started")

    def test_completed_acquisition_generates_started_and_completed_events(self) -> None:
        run = self.acquisition_repository.record_run("CASE-ACQ-TL-2", "DEVICE-ACQ-TL-2", profile="quick", status="running")
        self.acquisition_repository.update_status(
            run["acquisition_id"], status="completed", completed_at="2026-01-01 01:00:00", files_acquired=10
        )

        result = self.builder.build("CASE-ACQ-TL-2", "DEVICE-ACQ-TL-2")
        self.assertEqual(result["new_events"], 2)

        events = {
            event["event_type"]: event
            for event in self.timeline_repository.filter(case_number="CASE-ACQ-TL-2", device_uid="DEVICE-ACQ-TL-2")
        }
        self.assertIn("acquisition_started", events)
        self.assertIn("acquisition_completed", events)
        self.assertEqual(events["acquisition_completed"]["severity"], "Info")

    def test_completed_with_errors_is_flagged_as_warning(self) -> None:
        run = self.acquisition_repository.record_run("CASE-ACQ-TL-3", "DEVICE-ACQ-TL-3", profile="standard", status="running")
        self.acquisition_repository.update_status(
            run["acquisition_id"], status="completed_with_errors", completed_at="2026-01-01 01:00:00"
        )

        self.builder.build("CASE-ACQ-TL-3", "DEVICE-ACQ-TL-3")
        completed_event = self.timeline_repository.filter(
            case_number="CASE-ACQ-TL-3", device_uid="DEVICE-ACQ-TL-3", event_type="acquisition_completed"
        )[0]
        self.assertEqual(completed_event["severity"], "Warning")

    def test_incremental_rebuild_only_picks_up_new_runs(self) -> None:
        self.acquisition_repository.record_run("CASE-ACQ-TL-4", "DEVICE-ACQ-TL-4", profile="quick", status="running")
        first = self.builder.build("CASE-ACQ-TL-4", "DEVICE-ACQ-TL-4")
        self.assertEqual(first["new_events"], 1)

        second = self.builder.build("CASE-ACQ-TL-4", "DEVICE-ACQ-TL-4")
        self.assertEqual(second["new_events"], 0)

        self.acquisition_repository.record_run("CASE-ACQ-TL-4", "DEVICE-ACQ-TL-4", profile="quick", status="running")
        third = self.builder.build("CASE-ACQ-TL-4", "DEVICE-ACQ-TL-4")
        self.assertEqual(third["new_events"], 1)


class TimelineBuilderDeviceLifecycleSourceTests(unittest.TestCase):
    """DeviceLifecycleEventsSource depends on the real (shared) case/device registry.

    ``database.case_manager`` always reads/writes the shared application
    database regardless of the ``db_path`` used for evidence/timeline
    storage (pre-existing tech debt, see FORENSIC_ARCHITECTURE.md's
    "Ongoing hardening" section) -- so this is the one place a real
    case/device fixture is registered there, and it is fully cleaned up
    afterwards.
    """

    CASE_NUMBER = "CASE-TIMELINE-DEVICE-TEST-1"
    DEVICE_UID = "device-timeline-test-1"

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.db_path = str(Path(self._tmp_dir.name) / "evidence.db")
        self.builder = TimelineBuilder(self.db_path)
        self.timeline_repository = TimelineRepository(self.db_path)
        self.addCleanup(self._cleanup_shared_fixture)

        case_manager.create_case(
            {
                "case_number": self.CASE_NUMBER,
                "case_name": "Timeline device source test",
                "examiner_name": "Test Examiner",
            }
        )
        case_manager.create_device_record(
            self.CASE_NUMBER,
            self.DEVICE_UID,
            metadata={"model": "Pixel Timeline", "manufacturer": "Google", "android_version": "15", "serial": "SN-TL-1"},
        )

    def _cleanup_shared_fixture(self) -> None:
        conn = get_db()._connect()
        try:
            conn.execute(
                "DELETE FROM devices WHERE case_id IN (SELECT case_id FROM cases WHERE case_number = ?)",
                (self.CASE_NUMBER,),
            )
            conn.execute("DELETE FROM custody_events WHERE case_id IN (SELECT case_id FROM cases WHERE case_number = ?)", (self.CASE_NUMBER,))
            conn.execute("DELETE FROM cases WHERE case_number = ?", (self.CASE_NUMBER,))
            conn.commit()
        finally:
            conn.close()
        case_dir = case_manager._case_dir(self.CASE_NUMBER)
        if case_dir.exists():
            shutil.rmtree(case_dir, ignore_errors=True)

    def test_generates_connected_and_information_events_once(self) -> None:
        result = self.builder.build(self.CASE_NUMBER, self.DEVICE_UID)
        self.assertEqual(result["sources"]["device_lifecycle"]["inserted"], 2)

        events = {
            event["event_type"]: event
            for event in self.timeline_repository.filter(case_number=self.CASE_NUMBER, device_uid=self.DEVICE_UID)
        }
        self.assertIn("device_connected", events)
        self.assertIn("device_information", events)
        self.assertIn("Pixel Timeline", events["device_information"]["description"])

        # A second build must not re-generate the one-time device events.
        second_result = self.builder.build(self.CASE_NUMBER, self.DEVICE_UID)
        self.assertEqual(second_result["sources"]["device_lifecycle"]["inserted"], 0)


class TimelineEngineFacadeTests(unittest.TestCase):
    """TimelineEngine: build + search + bookmark, as a future consumer would use it."""

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = Path(self._tmp_dir.name)
        self.db_path = str(self.tmp_dir / "evidence.db")
        self.evidence_manager = EvidenceManager(self.db_path)
        self.engine = TimelineEngine(self.db_path)

    def _register_file(self, case_number: str, device_uid: str, name: str) -> None:
        path = self.tmp_dir / name
        path.write_text("data", encoding="utf-8")
        self.evidence_manager.register_file(case_number, device_uid, path, category="Documents", collector_name="documents")

    def test_build_timeline_for_single_device(self) -> None:
        self._register_file("CASE-ENGINE-1", "DEVICE-ENGINE-1", "a.txt")
        result = self.engine.build_timeline("CASE-ENGINE-1", "DEVICE-ENGINE-1")
        self.assertEqual(result["new_events"], 4)

    def test_build_timeline_for_all_devices_in_a_case(self) -> None:
        self._register_file("CASE-ENGINE-2", "DEVICE-A", "a.txt")
        self._register_file("CASE-ENGINE-2", "DEVICE-B", "b.txt")

        result = self.engine.build_timeline("CASE-ENGINE-2")
        self.assertEqual(result["new_events"], 8)
        self.assertEqual(len(result["runs"]), 2)

    def test_search_supports_keyword_and_pagination(self) -> None:
        self._register_file("CASE-ENGINE-3", "DEVICE-ENGINE-3", "special-report.txt")
        self.engine.build_timeline("CASE-ENGINE-3", "DEVICE-ENGINE-3")

        results = self.engine.search(case_number="CASE-ENGINE-3", keyword="special-report")
        self.assertEqual(len(results), 4)

        total = self.engine.count(case_number="CASE-ENGINE-3")
        page = self.engine.search(case_number="CASE-ENGINE-3", limit=2, offset=0)
        self.assertEqual(total, 4)
        self.assertEqual(len(page), 2)

    def test_bookmark_and_list_bookmarks(self) -> None:
        self._register_file("CASE-ENGINE-4", "DEVICE-ENGINE-4", "a.txt")
        self.engine.build_timeline("CASE-ENGINE-4", "DEVICE-ENGINE-4")
        events = self.engine.search(case_number="CASE-ENGINE-4")

        self.engine.bookmark_event(events[0]["timeline_id"], note="check this")
        bookmarks = self.engine.list_bookmarks(case_number="CASE-ENGINE-4")
        self.assertEqual(len(bookmarks), 1)
        self.assertEqual(bookmarks[0]["timeline_id"], events[0]["timeline_id"])

        self.engine.unbookmark_event(events[0]["timeline_id"])
        self.assertEqual(len(self.engine.list_bookmarks(case_number="CASE-ENGINE-4")), 0)


if __name__ == "__main__":
    unittest.main()
