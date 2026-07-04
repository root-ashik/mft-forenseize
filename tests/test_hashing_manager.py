import json
import tempfile
import unittest
from pathlib import Path

from core.hashing_manager import HashingManager


class HashingManagerTests(unittest.TestCase):
    def test_write_manifest_accepts_entries_as_first_argument(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            sample_path = tmp_path / "sample.txt"
            sample_path.write_text("hello forensic", encoding="utf-8")

            manager = HashingManager(root_dir=tmp_path)
            entry = manager.hash_file(sample_path)

            result = manager.write_manifest([entry])

            manifest_path = tmp_path / "hashes" / "manifest.json"
            csv_path = tmp_path / "hashes" / "manifest.csv"

            self.assertEqual(result["entries"], 1)
            self.assertTrue(manifest_path.exists())
            self.assertTrue(csv_path.exists())

            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(payload[0]["sha256"], entry["sha256"])


if __name__ == "__main__":
    unittest.main()
