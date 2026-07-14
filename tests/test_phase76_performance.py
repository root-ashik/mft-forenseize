"""Phase 7.6 — acquisition pipeline, discovery inventory, coverage, and progress."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.acquisition.coverage import build_coverage_report, write_coverage_report
from core.acquisition.discovery_inventory import build_discovery_inventory
from core.acquisition.pipeline import PipelineProgressCalculator
from core.acquisition.telemetry import TelemetryTracker
from database.repositories.evidence_repository import EvidenceRepository
from ui.evidence_viewer import EvidenceQueryWorker, format_results_summary


class PipelineProgressTests(unittest.TestCase):
    def test_phase_percent_maps_continuously(self) -> None:
        calc = PipelineProgressCalculator()
        self.assertEqual(calc.phase_percent("detect_device", 1.0), 2)
        self.assertEqual(calc.phase_percent("execute_acquisition", 0.5), 51)
        progress = calc.build("build_timeline", "Timeline", fraction=0.5)
        self.assertEqual(progress.phase, "build_timeline")
        self.assertGreater(progress.percent, 90)


class DiscoveryInventoryTests(unittest.TestCase):
    def test_build_discovery_inventory_records_inaccessible_paths(self) -> None:
        def fake_adb(command, timeout=None):
            args = command if isinstance(command, list) else command.split()
            text = " ".join(str(a) for a in args)
            if "/data/data" in text:
                if "[ -e" in text:
                    return "OK"
                if "find" in text:
                    raise PermissionError("permission denied")
            if "[ -e" in text:
                return ""
            if "du" in text:
                return "1024\t/sdcard"
            return ""

        payload = build_discovery_inventory(fake_adb, "/storage/emulated/0", timeout=5)
        self.assertIn("entries", payload)
        denied = [
            entry
            for entry in payload["entries"]
            if entry.get("reason_skipped") in ("permission denied", "Sandbox restricted")
        ]
        self.assertTrue(denied)


class CoverageReportTests(unittest.TestCase):
    def test_coverage_report_messaging_status(self) -> None:
        report = build_coverage_report(
            case_number="CASE-1",
            device_uid="device_1",
            stage_results={"whatsapp_media": {"status": "success"}},
            evidence_index=[{"category": "Images"}, {"category": "Videos"}],
            messaging_result={"whatsapp": {"sources_processed": 0, "new_messages": 0}},
        )
        self.assertTrue(report["artifacts"]["images"]["acquired_count"] >= 1)
        self.assertTrue(report["messaging"]["whatsapp"]["media"])
        self.assertFalse(report["messaging"]["whatsapp"]["database"])

    def test_write_coverage_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = write_coverage_report(root, {"case_number": "CASE-1"})
            self.assertTrue(path.exists())


class TelemetryTrackerTests(unittest.TestCase):
    def test_report_file_emits_pipeline_percent(self) -> None:
        events = []
        tracker = TelemetryTracker(stage_count=3, telemetry_callback=events.append, min_interval_seconds=0)
        tracker.set_totals(files_total=10, bytes_total=1000)
        tracker.begin_stage(1, "Media")
        tracker.report_file(100, "/sdcard/photo.jpg")
        self.assertEqual(len(events), 2)
        self.assertEqual(events[-1].files_done, 1)
        self.assertEqual(events[-1].current_file, "/sdcard/photo.jpg")


class EvidenceRepositoryBatchTests(unittest.TestCase):
    def test_upsert_many_single_transaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = str(Path(tmp) / "evidence.db")
            from database.mft_database import MFTDatabase

            MFTDatabase(db_path)
            repo = EvidenceRepository(db_path)
            rows = [
                {
                    "case_number": "CASE-1",
                    "device_uid": "device_1",
                    "filename": f"file_{index}.txt",
                    "path": str(Path(tmp) / f"file_{index}.txt"),
                    "destination_path": str(Path(tmp) / f"file_{index}.txt"),
                    "size": 1,
                    "sha256": "a" * 64,
                    "md5": "b" * 32,
                    "acquired_time": "2026-01-01 00:00:00",
                    "created_time": "2026-01-01 00:00:00",
                    "modified_time": "2026-01-01 00:00:00",
                    "file_type": "txt",
                    "extension": "txt",
                }
                for index in range(100)
            ]
            written = repo.upsert_many(rows)
            self.assertEqual(written, 100)
            self.assertEqual(repo.count(case_number="CASE-1"), 100)


class EvidenceViewerPaginationTests(unittest.TestCase):
    def test_format_results_summary_includes_page(self) -> None:
        text = format_results_summary(500, 50000, 50000, "", 500, page_index=10)
        self.assertIn("Page 11/", text)

    def test_query_worker_runs_off_thread_contract(self) -> None:
        repo = MagicMock()
        repo.count.return_value = 2
        repo.list_ids.return_value = [1, 2]
        repo.aggregate_stats.return_value = {"item_count": 2}
        worker = EvidenceQueryWorker(
            repo,
            case_number="CASE-1",
            device_uid="device_1",
            query_kwargs={},
            order_by="acquired_time DESC",
        )
        finished = []
        worker.finished.connect(lambda ids, total, stats: finished.append((ids, total, stats)))
        worker.run()
        self.assertEqual(finished[0][1], 2)
        self.assertEqual(finished[0][0], [1, 2])


if __name__ == "__main__":
    unittest.main()
