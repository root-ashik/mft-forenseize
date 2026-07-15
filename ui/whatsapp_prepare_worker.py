"""Background worker for WhatsApp backup decrypt + chat parsing."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import QApplication, QProgressDialog, QWidget

from ui.whatsapp_backup_prepare import (
    _whatsapp_chats_already_loaded,
    ensure_whatsapp_key_on_main_thread,
    prepare_whatsapp_backups,
    summarize_prepare_result,
)


class WhatsAppPrepareThread(QThread):
    """Run decrypt/parse on a dedicated thread (``QThread.run``), not the UI thread."""

    finished = Signal(bool, str)

    def __init__(
        self,
        case_number: str,
        device_uid: str,
        *,
        db_path: Optional[str] = None,
        force_parse: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.device_uid = device_uid
        self.db_path = db_path
        self.force_parse = force_parse

    def run(self) -> None:
        try:
            result = prepare_whatsapp_backups(
                self.case_number,
                self.device_uid,
                parent=None,
                db_path=self.db_path,
                prompt_if_needed=False,
                skip_parse_if_ready=not self.force_parse,
            )
            ready, message = summarize_prepare_result(result)
            self.finished.emit(ready, message)
        except Exception as exc:
            self.finished.emit(False, str(exc))


def run_whatsapp_prepare_async(
    parent: QWidget,
    *,
    case_number: str,
    device_uid: str,
    db_path: Optional[str] = None,
    on_complete: Callable[[bool, str], None],
    progress_title: str = "WhatsApp Backup",
    force_parse: bool = False,
) -> bool:
    """Prompt for key on the main thread, then decrypt/parse in the background.

    Returns False if the user cancelled key entry.
    """
    if not ensure_whatsapp_key_on_main_thread(case_number, device_uid, parent=parent):
        return False

    if not force_parse and _whatsapp_chats_already_loaded(case_number, device_uid, db_path=db_path):
        on_complete(True, "")
        return True

    progress = QProgressDialog(
        "Decrypting backup and loading chats...\nThis may take a few minutes.",
        None,
        0,
        0,
        parent,
    )
    progress.setWindowTitle(progress_title)
    progress.setWindowModality(Qt.WindowModality.ApplicationModal)
    progress.setMinimumDuration(0)
    progress.setValue(0)
    progress.show()
    QApplication.processEvents()

    thread = WhatsAppPrepareThread(
        case_number,
        device_uid,
        db_path=db_path,
        force_parse=force_parse,
        parent=parent,
    )

    def _cleanup() -> None:
        progress.close()
        thread.deleteLater()

    def _done(ready: bool, message: str) -> None:
        _cleanup()
        on_complete(ready, message)

    thread.finished.connect(_done)
    thread.start()
    return True
