"""Tests for generic tabular export helpers."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from core.reporting.tabular_export import export_rows_csv
from core.reporting.view_rows import CALL_COLUMNS, calls_to_rows
from core.device.calls_loader import DeviceCall


class TabularExportTests(unittest.TestCase):
    def test_export_rows_csv(self) -> None:
        call = DeviceCall(
            number="9999999999",
            display_name="Test",
            direction="incoming",
            call_type="voice",
            timestamp="2026-07-17",
            duration_seconds=30,
            source="device",
        )
        rows = calls_to_rows([call])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calls.csv"
            count = export_rows_csv(rows, CALL_COLUMNS, path)
            self.assertEqual(count, 1)
            with path.open(encoding="utf-8") as handle:
                parsed = list(csv.reader(handle))
            self.assertEqual(parsed[0][0], "Contact")
            self.assertEqual(parsed[1][0], "Test")


if __name__ == "__main__":
    unittest.main()
