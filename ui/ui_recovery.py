"""Recover the UI after a stuck task without restarting the application."""

from __future__ import annotations

from typing import Callable, Iterable, Optional

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QWidget


def close_stuck_modal_dialogs(except_widget: Optional[QWidget] = None) -> int:
    """Close visible modal progress dialogs left open after a failed task."""
    closed = 0
    app = QApplication.instance()
    if app is None:
        return closed
    for widget in app.topLevelWidgets():
        if widget is except_widget:
            continue
        if isinstance(widget, QDialog) and widget.isVisible():
            widget.close()
            closed += 1
    return closed


def recover_application_ui(
    parent: QWidget,
    *,
    reenable_widgets: Optional[Iterable[QWidget]] = None,
    extra_recover: Optional[Callable[[], None]] = None,
) -> None:
    """Best-effort UI reset: close orphan dialogs and re-enable controls."""
    closed = close_stuck_modal_dialogs(except_widget=parent.window())
    if reenable_widgets:
        for widget in reenable_widgets:
            if widget is None:
                continue
            try:
                widget.setEnabled(True)
            except RuntimeError:
                pass
    if extra_recover is not None:
        extra_recover()
    QMessageBox.information(
        parent,
        "UI Recovered",
        (
            "The interface has been reset.\n\n"
            f"Closed {closed} stuck dialog(s) and re-enabled controls.\n"
            "You can retry your last action — no restart required."
        ),
    )
