"""Tests for host disk-space guard."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.acquisition.disk_guard import assess_host_disk_space


class DiskGuardTests(unittest.TestCase):
    def test_assess_host_disk_space_returns_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report = assess_host_disk_space(Path(tmp), estimated_bytes=1024)
            self.assertGreater(report.host_free_bytes, 0)
            self.assertGreaterEqual(report.required_bytes, report.estimated_pull_bytes)
            self.assertTrue(report.message)


if __name__ == "__main__":
    unittest.main()
