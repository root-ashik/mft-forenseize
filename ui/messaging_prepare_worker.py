"""Background worker for parsing messaging app databases into conversations."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QWidget

from ui.background_task import run_cancellable_background_task


def _chats_already_loaded(
    case_number: str,
    device_uid: str,
    app_key: str,
    *,
    db_path: Optional[str] = None,
) -> bool:
    try:
        from core.messaging.conversation_viewer_service import ConversationViewerService

        service = ConversationViewerService(db_path)
        return service.count_conversations(case_number, device_uid, app_key=app_key) > 0
    except Exception:
        return False


class MessagingPrepareThread(QThread):
    progress = Signal(int, str, str)
    completed = Signal(bool, str)

    def __init__(
        self,
        case_number: str,
        device_uid: str,
        app_key: str,
        *,
        db_path: Optional[str] = None,
        force_parse: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.case_number = case_number
        self.device_uid = device_uid
        self.app_key = app_key
        self.db_path = db_path
        self.force_parse = force_parse

    def run(self) -> None:
        try:
            if not self.force_parse and _chats_already_loaded(
                self.case_number,
                self.device_uid,
                self.app_key,
                db_path=self.db_path,
            ):
                self.completed.emit(True, "")
                return

            from core.messaging.bootstrap import create_messaging_engine
            from core.messaging.parser_base import ParserContext
            from ui.whatsapp_backup_prepare import evidence_root_for_device

            evidence_root = evidence_root_for_device(self.case_number, self.device_uid)
            if evidence_root is None:
                self.completed.emit(False, "No acquired evidence found for this device.")
                return

            def _progress(percent: int, status: str, detail: str = "") -> None:
                self.progress.emit(percent, status, detail)

            engine = create_messaging_engine(db_path=self.db_path)
            context = ParserContext(
                case_number=self.case_number,
                device_uid=self.device_uid,
                evidence_root=str(evidence_root),
                progress_callback=_progress,
                lightweight_storage=True,
            )
            result = engine.execute_parser(self.app_key, context, publish_timeline=False)
            if result.get("sources_processed", 0) == 0:
                self.completed.emit(
                    False,
                    f"No {self.app_key.title()} chat databases were found. Re-run acquisition if the app is installed.",
                )
                return
            self.completed.emit(True, "")
        except Exception as exc:
            self.completed.emit(False, str(exc))


def run_messaging_prepare_async(
    parent: QWidget,
    *,
    case_number: str,
    device_uid: str,
    app_key: str,
    db_path: Optional[str] = None,
    on_complete: Callable[[bool, str], None],
    progress_title: str = "Loading Conversations",
    force_parse: bool = False,
) -> None:
    if not force_parse and _chats_already_loaded(case_number, device_uid, app_key, db_path=db_path):
        on_complete(True, "")
        return

    thread = MessagingPrepareThread(
        case_number,
        device_uid,
        app_key,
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
    )
