"""Background mail import worker."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QMessageBox, QWidget

from core.mail.engine import MailImportCancelled, MailInvestigationEngine
from ui.background_task import run_cancellable_background_task

_active_mail_import: Optional["MailImportThread"] = None

class MailImportThread(QThread):
    progress = Signal(int, str, str)
    completed = Signal(bool, str)

    def __init__(
        self,
        case_number: str,
        source_path: str,
        *,
        device_uid: str = "mail_import",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.source_path = source_path
        self.device_uid = device_uid

    def run(self) -> None:
        try:
            engine = MailInvestigationEngine(self.case_number, device_uid=self.device_uid)

            def _progress(percent: int, detail: str) -> None:
                self.progress.emit(int(percent), "Importing mail", detail)

            result = engine.import_path(
                Path(self.source_path),
                progress=_progress,
                should_cancel=self.isInterruptionRequested,
            )
            summary = (
                f"Indexed {result.messages_indexed} message(s), "
                f"{result.attachments_indexed} attachment(s)."
            )
            if result.source_profile:
                summary += f"\nSource profile: {result.source_profile}"
            if result.timeline_events:
                summary += f"\nTimeline events added: {result.timeline_events}"
            if result.warnings:
                summary += "\n" + "\n".join(result.warnings)
            if result.messages_indexed == 0 and not result.warnings:
                self.completed.emit(False, "No messages were indexed from the selected source.")
                return
            self.completed.emit(True, summary)
        except MailImportCancelled as exc:
            self.completed.emit(False, str(exc))
        except Exception as exc:
            self.completed.emit(False, str(exc))


def run_mail_import_async(
    parent: QWidget,
    *,
    case_number: str,
    source_path: str,
    device_uid: str = "mail_import",
    on_complete: Callable[[bool, str], None],
    progress_title: str = "Import Mail",
    show_success_dialog: bool = True,
) -> None:
    global _active_mail_import
    if _active_mail_import is not None and _active_mail_import.isRunning():
        QMessageBox.warning(
            parent,
            "Import Mail",
            "A mail import is already in progress. Wait for it to finish or click Cancel first.",
        )
        return

    thread = MailImportThread(case_number, source_path, device_uid=device_uid, parent=parent)
    _active_mail_import = thread

    def _done(success: bool, message: str, cancelled: bool) -> None:
        global _active_mail_import
        _active_mail_import = None
        if cancelled:
            on_complete(False, "")
            return
        on_complete(success, message)
    run_cancellable_background_task(
        parent,
        title=progress_title,
        thread=thread,
        progress_signal=thread.progress,
        completed_signal=thread.completed,
        on_complete=_done,
        show_success_dialog=show_success_dialog,
        success_title="Mail Import Complete",
    )
