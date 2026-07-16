"""Temporarily disable widgets during async work; always restore on exit."""

from __future__ import annotations

from typing import Dict, Iterable, Optional

from PySide6.QtWidgets import QWidget


class WidgetGuard:
    """Disable widgets on enter; restore prior enabled state on exit (even on error)."""

    def __init__(self, *widgets: QWidget) -> None:
        self._widgets = [widget for widget in widgets if widget is not None]
        self._states: Dict[QWidget, bool] = {}

    def __enter__(self) -> "WidgetGuard":
        for widget in self._widgets:
            self._states[widget] = widget.isEnabled()
            widget.setEnabled(False)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.restore()

    def restore(self) -> None:
        for widget, was_enabled in self._states.items():
            try:
                widget.setEnabled(was_enabled)
            except RuntimeError:
                pass
        self._states.clear()


def restore_widgets(*widgets: Optional[QWidget]) -> None:
    """Force-enable widgets after a stuck or failed background task."""
    for widget in widgets:
        if widget is None:
            continue
        try:
            widget.setEnabled(True)
        except RuntimeError:
            pass
