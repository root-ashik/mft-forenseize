"""Tests for connector export wait helpers."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from core.connector.session import EXPORT_COMPLETE_FILENAME, wait_for_connector_export


class ConnectorExportWaitTests(unittest.TestCase):
    def test_wait_for_connector_export_detects_marker(self) -> None:
        calls = {"count": 0}

        def run_adb(args, timeout=10):
            calls["count"] += 1
            if args[:2] == ["shell", "cat"]:
                return '{"status":"success","files_written":8}'
            return ""

        ready = wait_for_connector_export(
            run_adb,
            "/sdcard/Android/data/com.mftpro.forensic.connector/files/mft_export/session-1",
            timeout_seconds=2,
            poll_interval=0.1,
        )
        self.assertTrue(ready)
        self.assertGreater(calls["count"], 0)

    def test_wait_for_connector_export_times_out(self) -> None:
        run_adb = MagicMock(return_value="")
        ready = wait_for_connector_export(
            run_adb,
            "/sdcard/Android/data/com.mftpro.forensic.connector/files/mft_export/session-2",
            timeout_seconds=1,
            poll_interval=0.2,
        )
        self.assertFalse(ready)


if __name__ == "__main__":
    unittest.main()
