"""Phase 8.3 — Production Acquisition Engine tests."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.acquisition.adb_cache import ADBCache
from core.acquisition.progress_engine import ProductionProgressEngine, PRODUCTION_STAGE_RANGES
from core.acquisition.scheduler import AcquisitionScheduler
from core.acquisition.stage_pipeline import ProductionStagePipeline
from core.acquisition.state import AcquisitionState
from core.acquisition.weighted_progress import WeightedProgressCalculator
from core.extraction_manager import ExtractionManager


class ProductionProgressEngineTests(unittest.TestCase):
    def test_stage_bands_never_jump_to_completion(self) -> None:
        engine = ProductionProgressEngine()
        engine.set_stage("preparation", fraction=1.0)
        self.assertLessEqual(engine.percent(), 5)
        engine.set_stage("adb_acquisition", fraction=0.5)
        self.assertGreater(engine.percent(), 15)
        self.assertLess(engine.percent(), 75)
        engine.set_stage("reports", fraction=1.0)
        self.assertEqual(engine.percent(), 100)

    def test_production_ranges_cover_full_scale(self) -> None:
        starts = [start for _, start, _ in PRODUCTION_STAGE_RANGES]
        ends = [end for _, _, end in PRODUCTION_STAGE_RANGES]
        self.assertEqual(starts[0], 0)
        self.assertEqual(ends[-1], 100)


class AcquisitionSchedulerTests(unittest.TestCase):
    def test_chat_investigation_disables_browser(self) -> None:
        schedule = AcquisitionScheduler(investigation_type="chat_investigation").build()
        enabled = schedule.enabled_stage_names
        self.assertNotIn("browser_artifacts", enabled)
        self.assertNotIn("system_artifacts", enabled)
        self.assertNotIn("file_system_inventory", enabled)
        self.assertIn("whatsapp_media", enabled)
        self.assertIn("contacts", enabled)
        self.assertIn("media_files", enabled)
        self.assertIn("downloads", enabled)

    def test_full_logical_includes_browser(self) -> None:
        schedule = AcquisitionScheduler(investigation_type="full_logical").build()
        self.assertIn("browser_artifacts", schedule.enabled_stage_names)

    def test_messaging_before_browser_when_both_enabled(self) -> None:
        schedule = AcquisitionScheduler(investigation_type="full_logical").build()
        names = schedule.enabled_stage_names
        whatsapp_index = names.index("whatsapp_media")
        browser_index = names.index("browser_artifacts")
        self.assertLess(whatsapp_index, browser_index)


class ADBCacheTests(unittest.TestCase):
    def test_packages_cached_once(self) -> None:
        calls = {"count": 0}

        def fake_adb(command, timeout=None):
            calls["count"] += 1
            return "package:com.whatsapp\npackage:com.telegram.messenger\n"

        cache = ADBCache(fake_adb)
        first = cache.load_installed_packages()
        second = cache.load_installed_packages()
        self.assertEqual(first, second)
        self.assertEqual(calls["count"], 1)

    def test_sandbox_path_blocked_without_retry(self) -> None:
        cache = ADBCache(lambda command, timeout=None: "")
        cache.mark_path_inaccessible("/data/data", "sandbox_restricted")
        self.assertTrue(cache.is_path_blocked("/data/data/com.whatsapp"))


class WeightedProgressTests(unittest.TestCase):
    def test_adb_band_uses_15_to_75(self) -> None:
        calc = WeightedProgressCalculator({"whatsapp_media": {"estimated_size_bytes": 100}})
        calc.begin_stage("whatsapp_media")
        calc.update_intra_stage(bytes_done=50, bytes_total=100)
        percent = calc.percent()
        self.assertGreaterEqual(percent, 15)
        self.assertLessEqual(percent, 75)


class ProductionStagePipelineTests(unittest.TestCase):
    def test_checkpoint_written_after_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = AcquisitionState.start_new("custom")
            pipeline = ProductionStagePipeline(
                device_root=root,
                emit_progress=lambda **kwargs: None,
                log=lambda level, msg: msg,
                diagnostic=lambda *args, **kwargs: "",
            )
            pipeline.run_stage("case_preparation", lambda: {"status": "success"}, state)
            checkpoint_path = root / "acquisition_checkpoint.json"
            self.assertTrue(checkpoint_path.exists())
            payload = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            self.assertIn("case_preparation", payload.get("completed_stages", {}))


class EngineIntegrationTests(unittest.TestCase):
    def test_chat_investigation_skips_browser_parser(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            case_path = Path(tmp) / "CASE-83"
            case_path.mkdir(parents=True)
            adb = MagicMock()
            adb.run_adb.return_value = "OK"
            manager = ExtractionManager(adb, str(case_path), device_id="dev1", case_number="CASE-83")
            capability = {
                "total_estimated_files": 5,
                "total_estimated_bytes": 1024,
                "investigation_type": "chat_investigation",
            }
            with patch.object(manager.engine, "_parse_browser_after_acquisition") as browser_parse:
                with patch.object(manager.engine, "_parse_messaging_after_acquisition", return_value={}):
                    with patch.object(manager.engine, "_parse_system_after_acquisition", return_value={}):
                        with patch.object(manager.engine, "_build_timeline_after_acquisition", return_value={"new_events": 0}):
                            with patch.object(manager.engine, "_build_trails_after_acquisition", return_value={"trails_total": 0}):
                                with patch.object(manager.engine, "_run_chat_source_intelligence", return_value={}):
                                    with patch.object(manager.engine, "_finalize", return_value={"integrity_verification": {}}):
                                        manager.engine.run(
                                            stage_executor=lambda stage: {"status": "success"},
                                            profile="custom",
                                            custom_stages=["device_information"],
                                            capability_report=capability,
                                            investigation_type="chat_investigation",
                                            connector_callback=lambda: {"status": "skipped"},
                                        )
                browser_parse.assert_not_called()

    def test_connector_runs_before_adb_collectors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            case_path = Path(tmp) / "CASE-83B"
            case_path.mkdir(parents=True)
            adb = MagicMock()
            adb.run_adb.return_value = "OK"
            manager = ExtractionManager(adb, str(case_path), device_id="dev1", case_number="CASE-83B")
            order: list = []

            def connector_cb():
                order.append("connector")
                return {"status": "skipped"}

            def stage_executor(stage):
                order.append(f"adb:{stage}")
                return {"status": "success"}

            capability = {"total_estimated_files": 1, "total_estimated_bytes": 512}
            with patch.object(manager.engine, "_parse_messaging_after_acquisition", return_value={}):
                with patch.object(manager.engine, "_parse_browser_after_acquisition", return_value={}):
                    with patch.object(manager.engine, "_parse_system_after_acquisition", return_value={}):
                        with patch.object(manager.engine, "_build_timeline_after_acquisition", return_value={"new_events": 0}):
                            with patch.object(manager.engine, "_build_trails_after_acquisition", return_value={"trails_total": 0}):
                                with patch.object(manager.engine, "_run_chat_source_intelligence", return_value={}):
                                    with patch.object(manager.engine, "_finalize", return_value={"integrity_verification": {}}):
                                        manager.engine.run(
                                            stage_executor=stage_executor,
                                            profile="custom",
                                            custom_stages=["device_information", "whatsapp_media"],
                                            capability_report=capability,
                                            investigation_type="chat_investigation",
                                            connector_callback=connector_cb,
                                        )
            self.assertEqual(order[0], "connector")
            self.assertTrue(any(item.startswith("adb:") for item in order[1:]))


if __name__ == "__main__":
    unittest.main()
