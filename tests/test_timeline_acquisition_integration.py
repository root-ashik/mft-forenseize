"""Phase 4.2: automatic Timeline Engine build after a successful acquisition.

Every test uses an isolated, temp-file-backed database (``db_path=``) so
none of them ever touch the shared ``database/mft_evidence.db``.
"""

import tempfile
import unittest
from pathlib import Path

from core.extraction_manager import ExtractionManager
from database.repositories.timeline_repository import TimelineRepository
from database.repositories.timeline_source_repository import TimelineSourceRepository
from tests.adb_test_helpers import (
    is_shell_du_command,
    parse_shell_exists_path,
    parse_shell_find_root,
    respond_shell_exists,
    respond_shell_find,
)


class _DownloadsADBManager:
    """Fake device exposing two files under Download -- enough to drive a real acquisition run."""

    DOWNLOAD_ROOT = "/storage/emulated/0/Download"
    DOWNLOAD_FILES = {
        f"{DOWNLOAD_ROOT}/good.pdf",
        f"{DOWNLOAD_ROOT}/bad.pdf",
    }

    def __init__(self) -> None:
        self.calls = []

    def get_device_info(self):
        return {
            "model": "Pixel Test",
            "manufacturer": "Google",
            "android_version": "14",
            "serial": "SERIAL-1",
            "battery": "88%",
            "storage": "64 GB",
        }

    def run_adb(self, command, timeout=None):
        self.calls.append(list(command) if isinstance(command, list) else command.split())
        args = self.calls[-1]
        text = " ".join(str(a) for a in args)

        if "echo $EXTERNAL_STORAGE" in text:
            return "/storage/emulated/0"
        exists_path = parse_shell_exists_path(args)
        if exists_path is not None:
            return respond_shell_exists(exists_path, {self.DOWNLOAD_ROOT, *self.DOWNLOAD_FILES})
        root = parse_shell_find_root(args)
        if root is not None:
            return respond_shell_find(root, self.DOWNLOAD_FILES)
        if is_shell_du_command(args):
            return "2\t/x"
        if args[0] == "pull":
            remote = args[1]
            local_path = Path(args[2])
            local_path.parent.mkdir(parents=True, exist_ok=True)
            local_path.write_bytes(f"fake-bytes-for-{Path(remote).name}".encode("utf-8"))
            return ""
        return ""


def _make_manager(tmp_dir: str, adb, case_number: str, db_path: str) -> ExtractionManager:
    return ExtractionManager(
        adb_manager=adb,
        case_path=str(Path(tmp_dir) / case_number),
        device_id="device_1",
        case_number=case_number,
        db_path=db_path,
    )


class AutomaticTimelineBuildAfterAcquisitionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = self._tmp_dir.name
        self.db_path = str(Path(self.tmp_dir) / "evidence.db")
        self.timeline_repository = TimelineRepository(db_path=self.db_path)
        self.timeline_source_repository = TimelineSourceRepository(db_path=self.db_path)

    def test_successful_acquisition_populates_the_timeline(self) -> None:
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-TL-AUTO-1", self.db_path)

        result = manager.run_acquisition(profile="custom", custom_stages=["device_information", "downloads"])
        self.assertEqual(result["status"], "success")

        # The run() result and the acquisition_summary.json it produces both
        # additively surface the Timeline Engine's build result.
        timeline_result = result["summary"]["timeline"]
        self.assertGreater(timeline_result["new_events"], 0)

        events = self.timeline_repository.filter(case_number="CASE-TL-AUTO-1", device_uid="device_1")
        self.assertGreater(len(events), 0)
        event_types = {event["event_type"] for event in events}
        self.assertIn("evidence_registered", event_types)
        self.assertIn("acquisition_started", event_types)
        self.assertIn("acquisition_completed", event_types)

    def test_timeline_available_immediately_without_a_separate_build_call(self) -> None:
        """The caller never has to invoke TimelineEngine itself -- acquisition alone is enough."""
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-TL-AUTO-2", self.db_path)
        manager.run_acquisition(profile="custom", custom_stages=["downloads"])

        count = self.timeline_repository.count(case_number="CASE-TL-AUTO-2", device_uid="device_1")
        self.assertGreater(count, 0)

    def test_second_acquisition_run_does_not_duplicate_per_file_events(self) -> None:
        """Incremental rebuilds (Phase 4.1) keep working when triggered automatically.

        Two full runs against the same already-acquired files are, by
        design, two distinct ``acquisitions`` rows (the first already
        completed, so the second is a new run rather than a true resume
        of an interrupted one) -- so the acquisition-lifecycle event pair
        legitimately appears twice. What must never duplicate is the
        per-file evidence events, since the same two files are involved
        both times and ``dedup_key`` is keyed on the evidence row, not
        the acquisition run.
        """
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-TL-AUTO-3", self.db_path)

        first_result = manager.run_acquisition(profile="custom", custom_stages=["downloads"])
        first_count = self.timeline_repository.count(case_number="CASE-TL-AUTO-3", device_uid="device_1")
        first_registered = self.timeline_repository.count(
            case_number="CASE-TL-AUTO-3", device_uid="device_1", event_type="evidence_registered"
        )
        self.assertGreater(first_count, 0)
        self.assertGreater(first_result["summary"]["timeline"]["new_events"], 0)

        second_adb = _DownloadsADBManager()
        manager.adb_manager = second_adb
        manager.engine.adb_manager = second_adb
        manager.run_acquisition(profile="custom", custom_stages=["downloads"], resume=True)

        second_count = self.timeline_repository.count(case_number="CASE-TL-AUTO-3", device_uid="device_1")
        second_registered = self.timeline_repository.count(
            case_number="CASE-TL-AUTO-3", device_uid="device_1", event_type="evidence_registered"
        )
        self.assertEqual(second_registered, first_registered, "re-acquiring the same files must not duplicate file events")
        # Only the new run's own acquisition_started/acquisition_completed pair is added.
        self.assertEqual(second_count, first_count + 2)

    def test_timeline_source_watermarks_are_recorded_per_device(self) -> None:
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-TL-AUTO-4", self.db_path)
        manager.run_acquisition(profile="custom", custom_stages=["downloads"])

        watermarks = self.timeline_source_repository.list_for_case("CASE-TL-AUTO-4", "device_1")
        self.assertGreater(len(watermarks), 0)
        last_built_at = self.timeline_source_repository.get_latest_build_time("CASE-TL-AUTO-4", "device_1")
        self.assertIsNotNone(last_built_at)

    def test_acquisition_summary_json_includes_timeline_key(self) -> None:
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-TL-AUTO-5", self.db_path)
        manager.run_acquisition(profile="custom", custom_stages=["downloads"])

        summary_path = Path(manager.device_root) / "acquisition_summary.json"
        self.assertTrue(summary_path.exists())
        import json

        payload = json.loads(summary_path.read_text(encoding="utf-8"))
        self.assertIn("timeline", payload)
        self.assertGreaterEqual(payload["timeline"].get("new_events", 0), 0)


if __name__ == "__main__":
    unittest.main()
