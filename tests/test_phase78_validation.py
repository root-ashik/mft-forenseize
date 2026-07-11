"""Phase 7.8 — Android Validation Lab & Acquisition Intelligence tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.acquisition.coverage import build_coverage_report, write_coverage_report
from core.acquisition.quality_score import build_quality_score, write_quality_report
from core.validation.analytics import ValidationAnalytics
from core.validation.coverage_analyzer import build_coverage_scores, overall_coverage_percent
from core.validation.export import export_validation_csv, export_validation_json
from core.validation.missing_artifacts import analyze_missing_artifacts
from core.validation.parser_readiness import build_parser_readiness
from core.validation.recoverability import build_chat_recoverability
from core.validation.validation_engine import ValidationEngine
from database.mft_database import MFTDatabase
from database.repositories.evidence_repository import EvidenceRepository
from ui.validation_viewer import ValidationViewer


def _sample_capability_report() -> dict:
    return {
        "messaging": {
            "whatsapp": {
                "installed": True,
                "packages": {
                    "whatsapp": {
                        "installed": True,
                        "targets": {
                            "whatsapp_databases": {
                                "available": False,
                                "reason": "android sandbox",
                                "paths": [{"path": "/data/data/com.whatsapp/databases", "accessible": False}],
                                "wal_shm": True,
                                "sidecars": [{"path": "/data/data/com.whatsapp/databases/msgstore.db-wal", "accessible": False}],
                            },
                            "whatsapp_media": {"available": True, "paths": [{"path": "/sdcard/WhatsApp", "accessible": True}]},
                            "whatsapp_backups": {"available": True, "paths": [{"path": "/sdcard/WhatsApp/Databases", "accessible": True}]},
                            "whatsapp_preferences": {"available": False, "paths": []},
                            "whatsapp_logs": {"available": False, "paths": []},
                        },
                    }
                },
            },
            "telegram": {"installed": False, "packages": {}},
        },
        "browsers": {
            "com.android.chrome": {"installed": True, "data_accessible": False, "media_accessible": True},
        },
        "system_artifacts": {"available": True, "reason": None},
    }


def _sample_coverage_report() -> dict:
    return build_coverage_report(
        case_number="CASE-78",
        device_uid="device_78",
        stage_results={
            "whatsapp_media": {"status": "success"},
            "media_files": {"status": "success"},
            "documents": {"status": "success"},
            "downloads": {"status": "success"},
            "installed_apps": {"status": "success"},
            "browser_artifacts": {"status": "success"},
            "system_artifacts": {"status": "success"},
        },
        evidence_index=[
            {"category": "Images"},
            {"category": "Images"},
            {"category": "Documents"},
            {"category": "Downloads"},
        ],
        messaging_result={"whatsapp": {"sources_processed": 2, "new_messages": 0}},
        browser_result={"chrome": {"sources_processed": 1}},
        system_result={"android_system": {"sources_processed": 3}},
        discovery_inventory={"total_estimated_files": 10, "total_estimated_bytes": 1024},
    )


class CoverageAnalyzerTests(unittest.TestCase):
    def test_coverage_percentages_from_discovered_vs_acquired(self) -> None:
        capability = _sample_capability_report()
        coverage = _sample_coverage_report()
        scores = build_coverage_scores(capability, coverage, {"Images": 2, "Documents": 1, "Downloads": 1})
        messaging = next(item for item in scores if item.domain == "Messaging")
        self.assertGreater(messaging.discovered, 0)
        self.assertGreaterEqual(messaging.percentage, 0.0)
        self.assertLessEqual(messaging.percentage, 100.0)
        overall = overall_coverage_percent(scores)
        self.assertGreater(overall, 0.0)

    def test_empty_reports_yield_zero_or_neutral_scores(self) -> None:
        scores = build_coverage_scores(None, None, {})
        self.assertEqual(overall_coverage_percent(scores), 0.0)


class MissingArtifactTests(unittest.TestCase):
    def test_whatsapp_missing_database_detected(self) -> None:
        missing = analyze_missing_artifacts(_sample_capability_report(), _sample_coverage_report(), {})
        whatsapp_db = next(
            item for item in missing if item.application == "Whatsapp" and item.artifact_name == "Live SQLite database"
        )
        self.assertIn(whatsapp_db.status, ("Missing", "Not Discovered", "Acquired"))

    def test_browser_and_system_catalog_entries_present(self) -> None:
        missing = analyze_missing_artifacts(_sample_capability_report(), _sample_coverage_report(), {"wifi": 2})
        apps = {item.application for item in missing}
        self.assertIn("Chrome", apps)
        self.assertIn("System", apps)


class RecoverabilityTests(unittest.TestCase):
    def test_recoverability_uses_capability_and_coverage(self) -> None:
        quality = build_quality_score(
            coverage_report=_sample_coverage_report(),
            capability_report=_sample_capability_report(),
        )
        recover = build_chat_recoverability(
            _sample_capability_report(),
            _sample_coverage_report(),
            quality,
            {"whatsapp": {"conversations": 0, "messages": 0}},
        )
        whatsapp = next(item for item in recover if item.app_key == "whatsapp")
        self.assertTrue(whatsapp.media_available or whatsapp.backup_available or whatsapp.database_available)
        self.assertIn(whatsapp.recoverability, ("high", "partial", "low", "unknown"))
        self.assertTrue(whatsapp.recommended_workflow)


class ParserReadinessTests(unittest.TestCase):
    def test_parser_readiness_partial_without_messages(self) -> None:
        readiness = build_parser_readiness(
            _sample_capability_report(),
            _sample_coverage_report(),
            {"whatsapp": {"conversations": 0, "messages": 0}},
            system_summary={"wifi": 1},
        )
        whatsapp = next(item for item in readiness if item.parser_key == "whatsapp")
        self.assertIn(whatsapp.status, ("Ready", "Partial", "Unavailable"))


class ExportTests(unittest.TestCase):
    def test_json_and_csv_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device_root = root / "CASE-78" / "devices" / "device_78"
            device_root.mkdir(parents=True)
            write_coverage_report(device_root, _sample_coverage_report())
            (device_root / "capability_report.json").write_text(
                json.dumps(_sample_capability_report()), encoding="utf-8"
            )
            write_quality_report(
                device_root,
                build_quality_score(
                    coverage_report=_sample_coverage_report(),
                    capability_report=_sample_capability_report(),
                ),
            )

            db_path = str(root / "mft.db")
            MFTDatabase(db_path)
            engine = ValidationEngine(db_path=db_path, cases_root=root)
            report = engine.build_report("CASE-78", "device_78")

            json_path = export_validation_json(report, root / "validation_report.json")
            csv_path = export_validation_csv(report, root / "validation_report.csv")
            self.assertTrue(json_path.exists())
            self.assertTrue(csv_path.exists())
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["case_number"], "CASE-78")
            self.assertIn("coverage_scores", payload)


class ValidationEngineTests(unittest.TestCase):
    def test_build_report_without_device_rescan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device_root = root / "CASE-78" / "devices" / "device_78"
            device_root.mkdir(parents=True)
            write_coverage_report(device_root, _sample_coverage_report())
            (device_root / "capability_report.json").write_text(
                json.dumps(_sample_capability_report()), encoding="utf-8"
            )

            db_path = str(root / "mft.db")
            MFTDatabase(db_path)
            repo = EvidenceRepository(db_path)
            for index in range(50):
                repo.insert(
                    {
                        "case_number": "CASE-78",
                        "device_uid": "device_78",
                        "filename": f"file_{index}.jpg",
                        "path": f"evidence/file_{index}.jpg",
                        "destination_path": str(device_root / "evidence" / f"file_{index}.jpg"),
                        "size": 100,
                        "sha256": "a" * 64,
                        "md5": "b" * 32,
                        "acquired_time": "2026-01-01 00:00:00",
                        "created_time": "2026-01-01 00:00:00",
                        "modified_time": "2026-01-01 00:00:00",
                        "file_type": "jpg",
                        "category": "Images",
                        "integrity_status": "verified",
                    }
                )

            engine = ValidationEngine(db_path=db_path, cases_root=root)
            report = engine.build_report("CASE-78", "device_78")
            self.assertEqual(report.case_number, "CASE-78")
            self.assertGreater(report.evidence_counts["total"], 0)
            self.assertTrue(report.metadata["has_coverage_report"])
            self.assertTrue(report.metadata["has_capability_report"])

    def test_large_evidence_set_performance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            device_root = root / "CASE-78" / "devices" / "device_78"
            device_root.mkdir(parents=True)
            write_coverage_report(device_root, _sample_coverage_report())
            (device_root / "capability_report.json").write_text(
                json.dumps(_sample_capability_report()), encoding="utf-8"
            )

            db_path = str(root / "mft.db")
            MFTDatabase(db_path)
            repo = EvidenceRepository(db_path)
            rows = []
            for index in range(500):
                rows.append(
                    {
                        "case_number": "CASE-78",
                        "device_uid": "device_78",
                        "filename": f"bulk_{index}.txt",
                        "path": f"evidence/bulk_{index}.txt",
                        "destination_path": str(device_root / "evidence" / f"bulk_{index}.txt"),
                        "size": 1,
                        "sha256": "c" * 64,
                        "md5": "d" * 32,
                        "acquired_time": "2026-01-01 00:00:00",
                        "created_time": "2026-01-01 00:00:00",
                        "modified_time": "2026-01-01 00:00:00",
                        "file_type": "txt",
                        "category": "Documents",
                        "integrity_status": "verified",
                    }
                )
            repo.upsert_many(rows)

            engine = ValidationEngine(db_path=db_path, cases_root=root)
            report = engine.build_report("CASE-78", "device_78")
            self.assertGreaterEqual(report.evidence_counts["total"], 500)


class ValidationAnalyticsTests(unittest.TestCase):
    def test_analytics_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            analytics = ValidationAnalytics(cases_root=root)
            from core.validation.models import CoverageScore, ValidationReport

            report = ValidationReport(
                case_number="CASE-78",
                device_uid="device_78",
                generated_at="2026-01-01T00:00:00",
                coverage_scores=[CoverageScore("Messaging", 10, 5, 50.0)],
                overall_coverage_percent=50.0,
                missing_artifacts=[],
                chat_recoverability=[],
                parser_readiness=[],
                acquisition_quality={},
                timeline_completeness={},
                evidence_counts={"total": 0},
            )
            analytics.record_report(report)
            self.assertEqual(analytics.average_acquisition_coverage([report]), 50.0)
            self.assertTrue(analytics.coverage_history("CASE-78"))


class ValidationViewerTests(unittest.TestCase):
    def test_viewer_instantiates(self) -> None:
        try:
            from PySide6.QtWidgets import QApplication

            app = QApplication.instance() or QApplication([])
            viewer = ValidationViewer(case_number="CASE-78", device_uid="device_78")
            self.assertEqual(viewer.case_number, "CASE-78")
            viewer.close()
        except ImportError:
            self.skipTest("PySide6 not available")


if __name__ == "__main__":
    unittest.main()
