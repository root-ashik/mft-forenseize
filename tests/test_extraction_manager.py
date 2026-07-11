import tempfile
import unittest
from pathlib import Path

from core.extraction_manager import ExtractionManager


class FakeADBManager:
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
        self.calls.append((command, timeout))
        return ""


class RecoveryExtractionManager(ExtractionManager):
    def extract_downloads(self):
        raise RuntimeError("simulated stage failure")


class ExtractionManagerTests(unittest.TestCase):
    def test_run_full_acquisition_continues_after_stage_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            case_path = Path(tmp_dir)
            manager = RecoveryExtractionManager(
                adb_manager=FakeADBManager(),
                case_path=str(case_path),
                device_id="device_1",
                case_number="CASE-1",
                db_path=str(case_path / "evidence.db"),
            )

            result = manager.run_full_acquisition()

            self.assertEqual(result["status"], "success")
            self.assertEqual(result["results"]["downloads"]["status"], "error")
            self.assertEqual(result["results"]["documents"]["status"], "success")
            self.assertIn(result["results"]["whatsapp_media"]["status"], {"success", "partial"})

    def test_run_full_acquisition_writes_evidence_index(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            case_path = Path(tmp_dir)
            manager = ExtractionManager(
                adb_manager=FakeADBManager(),
                case_path=str(case_path),
                device_id="device_1",
                case_number="CASE-1",
                db_path=str(case_path / "evidence.db"),
            )

            result = manager.run_full_acquisition()

            index_path = manager.device_root / "evidence_index.json"
            self.assertTrue(index_path.exists())
            self.assertEqual(result["status"], "success")


if __name__ == "__main__":
    unittest.main()
