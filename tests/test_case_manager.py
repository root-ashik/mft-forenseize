import tempfile
import unittest
import uuid
from pathlib import Path

from database.case_manager import CaseManager


class CaseManagerTests(unittest.TestCase):
    def test_get_device_record_returns_created_record(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            manager = CaseManager(cases_root=tmp_dir)
            case_number = f"T-{uuid.uuid4().hex[:8]}"
            case = manager.create_case(
                {
                    "case_number": case_number,
                    "case_name": "Test Case",
                    "examiner_name": "Tester",
                    "organization": "Org",
                    "description": "Desc",
                }
            )

            created = manager.create_device_record(
                case["case_number"],
                f"device-{uuid.uuid4().hex[:8]}",
                {
                    "model": "Pixel",
                    "manufacturer": "Google",
                    "android_version": "14",
                    "serial": "ABC123",
                    "status": "added",
                },
            )

            found = manager.get_device_record(case["case_number"], created["device_uid"])

            self.assertIsNotNone(found)
            self.assertEqual(found["device_uid"], created["device_uid"])
            self.assertEqual(found["serial"], "ABC123")

    def test_same_device_uid_can_be_registered_in_multiple_cases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            manager = CaseManager(cases_root=tmp_dir)
            device_uid = f"device-{uuid.uuid4().hex[:8]}"

            first_case = manager.create_case(
                {
                    "case_number": f"T-{uuid.uuid4().hex[:8]}",
                    "case_name": "First Case",
                    "examiner_name": "Tester",
                }
            )
            second_case = manager.create_case(
                {
                    "case_number": f"T-{uuid.uuid4().hex[:8]}",
                    "case_name": "Second Case",
                    "examiner_name": "Tester",
                }
            )

            first_device = manager.create_device_record(first_case["case_number"], device_uid)
            second_device = manager.create_device_record(second_case["case_number"], device_uid)
            duplicate_second_device = manager.create_device_record(second_case["case_number"], device_uid)

            self.assertEqual(first_device["device_uid"], device_uid)
            self.assertEqual(second_device["device_uid"], device_uid)
            self.assertNotEqual(first_device["case_id"], second_device["case_id"])
            self.assertEqual(second_device["device_id"], duplicate_second_device["device_id"])


if __name__ == "__main__":
    unittest.main()
