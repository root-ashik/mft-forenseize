"""Tests for acquisition UI log filtering."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from core.extraction_manager import ExtractionManager


class ExtractionManagerUILogFilterTests(unittest.TestCase):
    def _manager(self) -> ExtractionManager:
        return ExtractionManager(
            adb_manager=MagicMock(),
            case_path="cases/test_case",
            device_id="device_1",
            case_number="test_case",
        )

    def test_adb_trace_not_sent_to_ui_callback(self) -> None:
        manager = self._manager()
        ui_messages: list[str] = []
        manager.set_log_callback(ui_messages.append)

        manager._diagnostic("INFO", "ADB START timeout=15s thread=Dummy: shell [ -e '/sdcard/Telegram/Logs' ] && echo OK")
        manager._diagnostic("INFO", "ADB ERROR after 0.12s exit=1: shell missing path")
        manager._diagnostic("INFO", "STAGE START: Telegram")

        self.assertEqual(ui_messages, ["[INFO] STAGE START: Telegram"])

    def test_discovery_inventory_not_sent_to_ui_callback(self) -> None:
        manager = self._manager()
        ui_messages: list[str] = []
        manager.set_log_callback(ui_messages.append)

        manager._diagnostic("INFO", "DISCOVERY INVENTORY START timeout=15s: /sdcard/Telegram")
        manager._diagnostic("INFO", "Discovering Telegram media")

        self.assertEqual(ui_messages, ["[INFO] Discovering Telegram media"])


if __name__ == "__main__":
    unittest.main()
