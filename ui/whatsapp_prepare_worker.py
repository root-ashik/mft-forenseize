"""Background worker for WhatsApp backup decrypt + chat parsing."""



from __future__ import annotations



from typing import Callable, Optional



from PySide6.QtCore import QThread, Signal

from PySide6.QtWidgets import QMessageBox, QWidget



from ui.background_task import run_cancellable_background_task

from ui.whatsapp_backup_prepare import (

    _whatsapp_chats_already_loaded,

    ensure_whatsapp_key_on_main_thread,

    prepare_whatsapp_backups,

    summarize_prepare_result,

)





class WhatsAppPrepareThread(QThread):

    """Run decrypt/parse on a dedicated thread (``QThread.run``), not the UI thread."""



    progress = Signal(int, str, str)

    completed = Signal(bool, str)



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



            def _emit_progress(percent: int, status: str, detail: str = "") -> None:

                if self.isInterruptionRequested():

                    raise InterruptedError("WhatsApp preparation cancelled.")

                self.progress.emit(percent, status, detail)



            result = prepare_whatsapp_backups(

                self.case_number,

                self.device_uid,

                parent=None,

                db_path=self.db_path,

                prompt_if_needed=False,

                skip_parse_if_ready=not self.force_parse,

                progress_callback=_emit_progress,

            )

            if self.isInterruptionRequested():

                self.completed.emit(False, "WhatsApp preparation cancelled.")

                return

            ready, message = summarize_prepare_result(result)

            self.completed.emit(ready, message)

        except InterruptedError as exc:

            self.completed.emit(False, str(exc))

        except Exception as exc:

            self.completed.emit(False, str(exc))





def run_whatsapp_prepare_async(

    parent: QWidget,

    *,

    case_number: str,

    device_uid: str,

    db_path: Optional[str] = None,

    on_complete: Callable[[bool, str], None],

    progress_title: str = "WhatsApp Backup",

    force_parse: bool = False,

    show_success_dialog: bool = True,

) -> bool:

    """Prompt for key on the main thread, then decrypt/parse in the background.



    Returns False if the user cancelled key entry.

    Always invokes ``on_complete`` — even on cancel, error, or stall recovery.

    """

    if not ensure_whatsapp_key_on_main_thread(case_number, device_uid, parent=parent):

        return False



    if not force_parse and _whatsapp_chats_already_loaded(case_number, device_uid, db_path=db_path):
        on_complete(True, "")
        return True



    thread = WhatsAppPrepareThread(

        case_number,

        device_uid,

        db_path=db_path,

        force_parse=force_parse,

        parent=parent,

    )



    def _wrapped_complete(success: bool, message: str, _cancelled: bool) -> None:

        on_complete(success, message)



    run_cancellable_background_task(

        parent,

        title=progress_title,

        thread=thread,

        progress_signal=thread.progress,

        completed_signal=thread.completed,

        on_complete=_wrapped_complete,

        show_success_dialog=show_success_dialog,

        success_title=progress_title,

    )

    return True


