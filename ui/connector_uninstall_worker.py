"""Run connector uninstall off the UI thread."""

from __future__ import annotations

from typing import Any, Dict

from PySide6.QtCore import QObject, Signal

from core.extraction_manager import ExtractionManager


class ConnectorUninstallWorker(QObject):
    finished = Signal(dict)

    def __init__(self, manager: ExtractionManager, choice: str) -> None:
        super().__init__()
        self._manager = manager
        self._choice = choice

    def run(self) -> None:
        try:
            result = self._manager.safe_uninstall_connector(self._choice)
        except Exception as exc:
            result = {"status": "error", "error": str(exc), "connector_removed": False}
        self.finished.emit(result)
