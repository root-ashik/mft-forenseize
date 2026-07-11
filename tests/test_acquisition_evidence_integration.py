"""Phase 3.2: AcquisitionEngine <-> Evidence Database integration tests.

Every test uses an isolated, temp-file-backed database (``db_path=``) so
none of them ever touch the shared ``database/mft_evidence.db``.
"""

import tempfile
import unittest
from pathlib import Path

from core.acquisition.base import BaseCollector, CollectorContext
from core.acquisition.downloads_collector import DownloadsCollector
from core.extraction_manager import ExtractionManager
from database.repositories.acquisition_repository import AcquisitionRepository
from database.repositories.evidence_repository import EvidenceRepository
from tests.adb_test_helpers import (
    is_shell_du_command,
    parse_shell_exists_path,
    parse_shell_find_root,
    respond_shell_exists,
    respond_shell_find,
)


class _DeviceInfoADBManager:
    """Minimal fake device: resolvable storage root, no pull-based artifacts."""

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
            return respond_shell_exists(exists_path, set())
        root = parse_shell_find_root(args)
        if root is not None:
            return respond_shell_find(root, set())
        if is_shell_du_command(args):
            return "0\t/x"
        return ""


class _DownloadsADBManager(_DeviceInfoADBManager):
    """Fake device exposing two files under Download; one can be made to fail on pull."""

    DOWNLOAD_ROOT = "/storage/emulated/0/Download"
    DOWNLOAD_FILES = {
        f"{DOWNLOAD_ROOT}/good.pdf",
        f"{DOWNLOAD_ROOT}/bad.pdf",
    }

    def __init__(self, fail_on_filename=None) -> None:
        super().__init__()
        self.fail_on_filename = fail_on_filename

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
            if self.fail_on_filename and self.fail_on_filename in remote:
                raise RuntimeError("simulated transient pull failure")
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


class RegisterEvidenceHookUnitTests(unittest.TestCase):
    """Directly exercises the Acquire -> Hash -> Register hook on BaseCollector."""

    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        tmp_dir = Path(self._tmp_dir.name)
        self.db_path = str(tmp_dir / "evidence.db")
        self.device_root = tmp_dir / "device"
        self.evidence_root = self.device_root / "evidence"
        self.evidence_root.mkdir(parents=True, exist_ok=True)
        self.evidence_index = []
        self.repository = EvidenceRepository(db_path=self.db_path)

        def register_evidence(entry):
            from core.evidence.manager import EvidenceManager

            manager = EvidenceManager(self.db_path)
            absolute_path = self.device_root / entry["path"]
            return manager.register_file(
                "CASE-HOOK-1",
                "device_1",
                absolute_path,
                sha256=entry.get("sha256"),
                md5=entry.get("md5"),
                size=entry.get("size"),
                category=entry.get("category"),
                source_path=entry.get("source_path"),
                collector_name=entry.get("collector"),
            )

        self.ctx = CollectorContext(
            adb_manager=None,
            case_number="CASE-HOOK-1",
            device_id="device_1",
            device_root=self.device_root,
            evidence_root=self.evidence_root,
            run_adb=lambda *a, **k: "",
            log=lambda level, message: f"[{level}] {message}",
            diagnostic=lambda *args, **kwargs: "",
            write_log=lambda action, status: None,
            evidence_index=self.evidence_index,
            discovery_timeout=10,
            pull_timeout=10,
            register_evidence=register_evidence,
        )
        self.collector = BaseCollector(self.ctx)
        self.collector.name = "test_collector"

    def _write_sample_file(self, name: str = "sample.txt") -> Path:
        target = self.evidence_root / "documents" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("evidence content", encoding="utf-8")
        return target

    def test_file_is_registered_immediately_without_finalize(self) -> None:
        """Registration happens the moment a file is hashed, not in a later batch step."""
        target = self._write_sample_file()
        self.collector._append_evidence_index_entry(target, "Documents", "documents", "unit-test", source_path="/remote/sample.txt")

        self.assertEqual(self.repository.count(case_number="CASE-HOOK-1"), 1)
        record = self.repository.filter(case_number="CASE-HOOK-1")[0]
        self.assertEqual(record["filename"], "sample.txt")
        self.assertEqual(record["acquisition_status"], "acquired")

    def test_registering_the_same_path_twice_does_not_duplicate(self) -> None:
        target = self._write_sample_file()
        self.collector._append_evidence_index_entry(target, "Documents", "documents", "unit-test", source_path="/remote/sample.txt")
        self.collector._append_evidence_index_entry(target, "Documents", "documents", "unit-test", source_path="/remote/sample.txt")

        self.assertEqual(self.repository.count(case_number="CASE-HOOK-1"), 1)


class AcquisitionEngineDatabaseIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp_dir.cleanup)
        self.tmp_dir = self._tmp_dir.name
        self.db_path = str(Path(self.tmp_dir) / "evidence.db")

    def test_metadata_correctness_for_pulled_and_written_artifacts(self) -> None:
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-META-1", self.db_path)

        result = manager.run_acquisition(profile="custom", custom_stages=["device_information", "downloads"])
        self.assertEqual(result["status"], "success")

        evidence_repository = EvidenceRepository(db_path=self.db_path)
        records = evidence_repository.filter(case_number="CASE-META-1", device_uid="device_1")
        by_filename = {record["filename"]: record for record in records}

        pdf_record = by_filename["good.pdf"]
        self.assertEqual(pdf_record["case_number"], "CASE-META-1")
        self.assertEqual(pdf_record["device_uid"], "device_1")
        self.assertEqual(pdf_record["collector_name"], "downloads")
        self.assertEqual(pdf_record["category"], "Documents")
        self.assertEqual(pdf_record["artifact_type"], "Document")
        self.assertEqual(pdf_record["extension"], "pdf")
        self.assertEqual(pdf_record["source_path"], "/storage/emulated/0/Download/good.pdf")
        self.assertEqual(pdf_record["destination_path"], pdf_record["path"])
        self.assertTrue(pdf_record["size"] > 0)
        self.assertEqual(len(pdf_record["sha256"]), 64)
        self.assertEqual(len(pdf_record["md5"]), 32)
        for time_field in ("created_time", "modified_time", "accessed_time", "acquired_time"):
            self.assertIsNotNone(pdf_record[time_field])
        self.assertEqual(pdf_record["mime_type"], "application/pdf")
        self.assertEqual(pdf_record["acquisition_status"], "acquired")
        self.assertEqual(pdf_record["integrity_status"], "verified")

        device_info_record = by_filename["device_info.json"]
        self.assertEqual(device_info_record["collector_name"], "device_information")
        self.assertEqual(device_info_record["category"], "Device Information")

    def test_duplicate_prevention_across_independent_runs(self) -> None:
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-DUP-1", self.db_path)
        manager.run_acquisition(profile="custom", custom_stages=["downloads"])
        manager.run_acquisition(profile="custom", custom_stages=["downloads"])

        evidence_repository = EvidenceRepository(db_path=self.db_path)
        records = evidence_repository.filter(case_number="CASE-DUP-1", device_uid="device_1")
        filenames = [record["filename"] for record in records]
        self.assertEqual(sorted(filenames), ["bad.pdf", "good.pdf"])
        self.assertEqual(len(records), 2, "re-running acquisition for the same files must update, not duplicate")

    def test_resume_does_not_create_duplicate_evidence_records(self) -> None:
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-RESUME-DB-1", self.db_path)
        manager.run_acquisition(profile="custom", custom_stages=["downloads"])

        evidence_repository = EvidenceRepository(db_path=self.db_path)
        count_after_first_run = evidence_repository.count(case_number="CASE-RESUME-DB-1")
        self.assertEqual(count_after_first_run, 2)

        second_adb = _DownloadsADBManager()
        manager.adb_manager = second_adb
        manager.engine.adb_manager = second_adb
        manager.run_acquisition(profile="custom", custom_stages=["downloads"], resume=True)

        count_after_resume = evidence_repository.count(case_number="CASE-RESUME-DB-1")
        self.assertEqual(count_after_resume, 2, "resuming must not create additional evidence rows for already-acquired files")
        pull_calls = [call for call in second_adb.calls if call and call[0] == "pull"]
        self.assertEqual(pull_calls, [], "resumed run must not re-pull an already-acquired file")

    def test_failed_file_pull_is_counted_and_does_not_abort_the_stage(self) -> None:
        adb = _DownloadsADBManager(fail_on_filename="bad.pdf")
        manager = _make_manager(self.tmp_dir, adb, "CASE-FAIL-1", self.db_path)

        result = manager.run_acquisition(profile="custom", custom_stages=["downloads"])

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["results"]["downloads"]["status"], "success", "one bad file must not fail the whole stage")
        self.assertEqual(result["summary"]["files_failed"], 1)

        evidence_repository = EvidenceRepository(db_path=self.db_path)
        records = evidence_repository.filter(case_number="CASE-FAIL-1", device_uid="device_1")
        filenames = {record["filename"] for record in records}
        self.assertIn("good.pdf", filenames)
        self.assertNotIn("bad.pdf", filenames, "a file that never downloaded must not get an evidence row")

    def test_acquisitions_table_lifecycle(self) -> None:
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-LIFECYCLE-1", self.db_path)

        result = manager.run_acquisition(profile="custom", custom_stages=["device_information", "downloads"])

        acquisition_repository = AcquisitionRepository(db_path=self.db_path)
        runs = acquisition_repository.list_by_case("CASE-LIFECYCLE-1")
        self.assertEqual(len(runs), 1)
        run = runs[0]

        self.assertEqual(run["case_number"], "CASE-LIFECYCLE-1")
        self.assertEqual(run["device_uid"], "device_1")
        self.assertEqual(run["profile"], "custom")
        self.assertIsNotNone(run["started_at"])
        self.assertIsNotNone(run["completed_at"])
        self.assertEqual(run["status"], "completed")
        # device_info.json + good.pdf + bad.pdf
        self.assertEqual(run["files_acquired"], 3)
        self.assertTrue(run["total_size"] > 0)
        self.assertEqual(run["verified_count"], 3)
        self.assertEqual(run["mismatched_count"], 0)
        self.assertEqual(run["missing_count"], 0)

        # The same, database-backed run record is also embedded in the
        # summary written to acquisition_summary.json.
        self.assertEqual(result["summary"]["acquisition_run"]["acquisition_id"], run["acquisition_id"])

    def test_acquisition_status_updated_after_integrity_verification(self) -> None:
        adb = _DownloadsADBManager()
        manager = _make_manager(self.tmp_dir, adb, "CASE-VERIFY-1", self.db_path)
        manager.run_acquisition(profile="custom", custom_stages=["downloads"])

        evidence_repository = EvidenceRepository(db_path=self.db_path)
        record = evidence_repository.filter(case_number="CASE-VERIFY-1")[0]
        self.assertEqual(record["acquisition_status"], "acquired")
        self.assertEqual(record["integrity_status"], "verified")


if __name__ == "__main__":
    unittest.main()
