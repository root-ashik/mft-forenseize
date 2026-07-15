"""Qt helpers for thread-safe UI wiring (Phase 10.1.5)."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt


def connect_queued(signal, slot: Callable) -> None:
    """Connect ``signal`` to ``slot`` using an explicit queued connection."""
    signal.connect(slot, Qt.ConnectionType.QueuedConnection)
