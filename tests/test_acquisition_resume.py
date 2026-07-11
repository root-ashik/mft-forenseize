import tempfile
import unittest
from pathlib import Path

from core.acquisition.base import BaseCollector, CollectorContext
from core.acquisition.downloads_collector import DownloadsCollector
from core.extraction_manager import ExtractionManager
from tests.adb_test_helpers import (
    is_shell_du_command,
    parse_shell_exists_path,
    parse_shell_find_root,
    respond_shell_exists,
    respond_shell_find,
)


class RecordingFakeADBManager:
    """Deterministic fake device: one file under Download, resolvable storage root."""

    DOWNLOAD_ROOT = "/storage/emulated/0/Download"
    DOWNLOAD_FILES = {f"{DOWNLOAD_ROOT}/report.pdf"}

    def __init__(self) -> None:
        self.calls = []

    def get_device_info(self):
        return {
            "model": "Test",
            "manufacturer": "Test",
            "android_version": "13",
            "serial": "SERIAL",
            "battery": "100%",
            "storage": "1 TB",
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
            return "1\t/x"
        if args[0] == "pull":
            local_path = Path(args[2])
            local_path.parent.mkdir(parents=True, exist_ok=True)
            local_path.write_bytes(b"fake-bytes")
            return ""
        return ""


def _make_context(tmp_dir: Path, run_adb, resume_completed_paths=None) -> CollectorContext:
    device_root = tmp_dir / "device"
    evidence_root = device_root / "evidence"
    evidence_root.mkdir(parents=True, exist_ok=True)
    evidence_index = []
    return CollectorContext(
        adb_manager=None,
        case_number="CASE-RESUME-UNIT",
        device_id="device_1",
        device_root=device_root,
        evidence_root=evidence_root,
        run_adb=run_adb,
        log=lambda level, message: f"[{level}] {message}",
        diagnostic=lambda *args, **kwargs: "",
        write_log=lambda action, status: None,
        evidence_index=evidence_index,
        discovery_timeout=10,
        pull_timeout=10,
        storage_root="/storage/emulated/0",
        resume_completed_paths=resume_completed_paths or set(),
    )


class PullRemotePathResumeTests(unittest.TestCase):
    def test_file_already_in_resume_index_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            adb = RecordingFakeADBManager()
            # Destination path a fresh pull of report.pdf would produce.
            already_done_relative = "evidence/documents/report.pdf"
            ctx = _make_context(tmp_dir, adb.run_adb, resume_completed_paths={already_done_relative})
            collector = DownloadsCollector(ctx)

            target_dir = ctx.evidence_root / "downloads"
            success = collector._pull_remote_path(
                "/storage/emulated/0/Download", target_dir, stage_label="Downloads", source_hint="/storage/emulated/0/Download"
            )

            self.assertTrue(success)
            pull_calls = [call for call in adb.calls if call[0] == "pull"]
            self.assertEqual(pull_calls, [], "resumed file must not be re-pulled")
            self.assertEqual(ctx.evidence_index, [], "no new evidence-index entry should be added for a skipped file")

    def test_file_not_in_resume_index_is_pulled_normally(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            adb = RecordingFakeADBManager()
            ctx = _make_context(tmp_dir, adb.run_adb, resume_completed_paths=set())
            collector = DownloadsCollector(ctx)

            target_dir = ctx.evidence_root / "downloads"
            success = collector._pull_remote_path(
                "/storage/emulated/0/Download", target_dir, stage_label="Downloads", source_hint="/storage/emulated/0/Download"
            )

            self.assertTrue(success)
            pull_calls = [call for call in adb.calls if call[0] == "pull"]
            self.assertEqual(len(pull_calls), 1)
            self.assertEqual(len(ctx.evidence_index), 1)
            self.assertEqual(ctx.evidence_index[0]["source_path"], "/storage/emulated/0/Download/report.pdf")
            self.assertEqual(ctx.evidence_index[0]["collector"], "downloads")


class EngineResumeTests(unittest.TestCase):
    def test_resume_skips_stages_already_marked_success(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_str:
            case_path = Path(tmp_dir_str)
            first_adb = RecordingFakeADBManager()
            manager = ExtractionManager(
                adb_manager=first_adb,
                case_path=str(case_path),
                device_id="device_1",
                case_number="CASE-RESUME-ENGINE",
                db_path=str(case_path / "evidence.db"),
            )

            first_result = manager.run_acquisition(profile="quick")
            self.assertEqual(first_result["status"], "success")
            for stage_result in first_result["results"].values():
                self.assertEqual(stage_result.get("status"), "success")

            state_path = manager.device_root / "acquisition_state.json"
            self.assertTrue(state_path.exists())

            second_adb = RecordingFakeADBManager()
            manager.adb_manager = second_adb
            manager.engine.adb_manager = second_adb

            resumed_result = manager.run_acquisition(profile="quick", resume=True)

            self.assertEqual(resumed_result["status"], "success")
            for stage_name, stage_result in resumed_result["results"].items():
                self.assertTrue(stage_result.get("resumed"), f"expected {stage_name} to be skipped on resume")

            # A resumed run whose stages are all already complete should not
            # need to issue any further adb "pull"/"shell find" calls for work.
            pull_calls = [call for call in second_adb.calls if call and call[0] == "pull"]
            self.assertEqual(pull_calls, [])


if __name__ == "__main__":
    unittest.main()
