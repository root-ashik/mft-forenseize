"""Phase 7.9 — Real Device Validation & Acquisition Optimization tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from core.acquisition.diagnostics import AcquisitionDiagnosticsCollector, write_acquisition_diagnostics
from core.acquisition.diagnostics_export import export_diagnostics_csv, export_diagnostics_json
from core.acquisition.diagnostics_report import build_acquisition_diagnostics_report
from core.acquisition.optimizer import analyze_acquisition, generate_optimization_suggestions
from core.acquisition.performance_metrics import build_performance_metrics
from core.acquisition.weighted_progress import WeightedProgressCalculator
from core.acquisition.telemetry import TelemetryTracker
from ui.acquisition_diagnostics_viewer import AcquisitionDiagnosticsViewer


class DiagnosticsCollectorTests(unittest.TestCase):
    def test_record_artifact_attempt(self) -> None:
        collector = AcquisitionDiagnosticsCollector("CASE-79", "device_79")
        collector.record_attempt("/sdcard/WhatsApp/msgstore.db", collector="whatsapp_media", success=True, bytes_transferred=1024, elapsed_seconds=0.5)
        collector.record_attempt("/sdcard/WhatsApp/msgstore.db", collector="whatsapp_media", success=False, failure_reason="timeout")
        self.assertEqual(len(collector.artifacts), 2)
        self.assertEqual(collector.artifacts[-1].retry_count, 1)

    def test_stage_timings(self) -> None:
        collector = AcquisitionDiagnosticsCollector("CASE-79", "device_79")
        collector.begin_stage("whatsapp_media", "WhatsApp")
        collector.end_stage("whatsapp_media", {"status": "success"})
        self.assertIn("whatsapp_media", collector.stage_timings)


class OptimizerTests(unittest.TestCase):
    def test_detect_duplicates_and_failures(self) -> None:
        diagnostics = {
            "artifacts": [
                {"artifact_path": "/slow/dir/a.jpg", "elapsed_seconds": 10, "bytes_transferred": 100, "acquisition_attempted": True, "success": True, "collector": "media"},
                {"artifact_path": "/data/data/com.whatsapp/databases", "acquisition_attempted": True, "success": False, "failure_reason": "android sandbox", "collector": "whatsapp"},
            ]
        }
        evidence = [
            {"path": "evidence/a.jpg", "sha256": "abc" * 21 + "a"},
            {"path": "evidence/a_copy.jpg", "sha256": "abc" * 21 + "a"},
        ]
        analysis = analyze_acquisition(diagnostics, evidence_index=evidence, skip_log=[{"path": "/empty", "reason": "empty folder"}])
        self.assertTrue(analysis["failed_paths"])
        self.assertTrue(analysis["duplicate_pulls"])
        suggestions = generate_optimization_suggestions(analysis)
        self.assertTrue(suggestions)


class WeightedProgressTests(unittest.TestCase):
    def test_smooth_weighted_percent(self) -> None:
        calc = WeightedProgressCalculator({"media_files": {"file_count": 100}, "whatsapp_media": {"file_count": 50}})
        calc.begin_stage("media_files")
        calc.update_intra_stage(files_done=50, files_total=100)
        mid = calc.percent()
        calc.complete_stage("media_files")
        calc.begin_stage("whatsapp_media")
        calc.update_intra_stage(files_done=25, files_total=50)
        after = calc.percent()
        self.assertGreater(after, mid)
        self.assertGreaterEqual(mid, 18)
        self.assertLessEqual(after, 85)


class PerformanceMetricsTests(unittest.TestCase):
    def test_throughput_calculation(self) -> None:
        metrics = build_performance_metrics(
            diagnostics={"elapsed_seconds": 10, "artifacts": [{"bytes_transferred": 10 * 1024 * 1024, "success": True, "acquisition_attempted": True}]},
            evidence_registered=100,
            total_bytes=10 * 1024 * 1024,
        )
        self.assertGreater(metrics["acquisition_throughput_mbps"], 0)
        self.assertGreater(metrics["files_per_second"], 0)


class DiagnosticsExportTests(unittest.TestCase):
    def test_json_and_csv_export(self) -> None:
        collector = AcquisitionDiagnosticsCollector("CASE-79", "device_79")
        report = build_acquisition_diagnostics_report(collector, skip_log=[{"path": "/x", "reason": "sandbox"}])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            json_path = export_diagnostics_json(report, root / "acquisition_diagnostics.json")
            csv_path = export_diagnostics_csv(report, root / "acquisition_diagnostics.csv")
            self.assertTrue(json_path.exists())
            self.assertTrue(csv_path.exists())
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["case_number"], "CASE-79")


class PartialAcquisitionTests(unittest.TestCase):
    def test_partial_acquisition_diagnostics(self) -> None:
        collector = AcquisitionDiagnosticsCollector("CASE-79", "device_79")
        collector.record_discovery("/sdcard/Telegram", file_count=0, collector="telegram_media")
        collector.record_attempt("/data/data/org.telegram.messenger", success=False, failure_reason="android sandbox", collector="telegram_media")
        report = build_acquisition_diagnostics_report(collector)
        self.assertGreater(report["failure_count"], 0)
        chat = report.get("chat_diagnostics") or []
        self.assertEqual(len(chat), 5)


class TelemetryProgressTests(unittest.TestCase):
    def test_telemetry_includes_elapsed_and_context(self) -> None:
        events = []
        tracker = TelemetryTracker(stage_count=2, telemetry_callback=events.append, min_interval_seconds=0)
        tracker.set_context(stage="WhatsApp", application="WhatsApp", artifact="msgstore.db")
        tracker.begin_stage(1, "WhatsApp", application="WhatsApp")
        tracker.report_file(100, "evidence/file.jpg")
        self.assertTrue(events)
        last = events[-1]
        self.assertEqual(last.current_application, "WhatsApp")
        self.assertGreaterEqual(last.elapsed_seconds, 0)


class DiagnosticsViewerTests(unittest.TestCase):
    def test_viewer_instantiates(self) -> None:
        try:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance() or QApplication([])
            viewer = AcquisitionDiagnosticsViewer(case_number="CASE-79", device_uid="device_79")
            self.assertEqual(viewer.case_number, "CASE-79")
            viewer.close()
        except ImportError:
            self.skipTest("PySide6 not available")


class WriteDiagnosticsTests(unittest.TestCase):
    def test_write_acquisition_diagnostics_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = {"case_number": "CASE-79", "artifacts": []}
            path = write_acquisition_diagnostics(root, report)
            self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()
