"""Tests for cancellable background task UI."""

from __future__ import annotations

import sys
import unittest

from PySide6.QtCore import QThread, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ui.background_task import CancellableProgressDialog, run_cancellable_background_task

_APP = QApplication.instance() or QApplication(sys.argv)


class _DemoWorker(QThread):
    progress = Signal(int, str, str)
    completed = Signal(bool, str)

    def run(self) -> None:
        self.progress.emit(50, "Halfway", "detail")
        self.completed.emit(True, "done")


class BackgroundTaskTests(unittest.TestCase):
    def test_progress_dialog_constructs(self) -> None:
        dialog = CancellableProgressDialog("Test", None)
        dialog.update_progress(10, "Working", "step 1")
        self.assertEqual(dialog._bar.value(), 10)

    def test_cancellable_task_invokes_complete(self) -> None:
        outcomes: list[tuple[bool, str, bool]] = []

        def _on_complete(success: bool, message: str, cancelled: bool) -> None:
            outcomes.append((success, message, cancelled))

        thread = _DemoWorker()
        run_cancellable_background_task(
            None,
            title="Test Task",
            thread=thread,
            progress_signal=thread.progress,
            completed_signal=thread.completed,
            on_complete=_on_complete,
        )
        thread.wait(5000)
        for _ in range(20):
            QTest.qWait(50)
        self.assertTrue(outcomes)
        self.assertTrue(outcomes[0][0])


if __name__ == "__main__":
    unittest.main()
