"""Background worker for parsing acquired browser databases."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QWidget

from ui.background_task import run_cancellable_background_task


def _browser_data_loaded(
    case_number: str,
    device_uid: str,
    *,
    app_key: Optional[str] = None,
    db_path: Optional[str] = None,
) -> bool:
    try:
        from database.repositories.browser_search_repository import BrowserSearchFilters, BrowserSearchRepository

        repo = BrowserSearchRepository(db_path)
        return (
            repo.count(
                BrowserSearchFilters(
                    case_number=case_number,
                    device_uid=device_uid,
                    app_key=app_key,
                )
            )
            > 0
        )
    except Exception:
        return False


class BrowserPrepareThread(QThread):
    progress = Signal(int, str, str)
    completed = Signal(bool, str)

    def __init__(
        self,
        case_number: str,
        device_uid: str,
        *,
        app_key: Optional[str] = None,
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
            if self.isInterruptionRequested():
                self.completed.emit(False, "Cancelled")
                return

            self.progress.emit(2, "Preparing browser data", "Checking indexed artifacts…")

            from core.browser.bootstrap import create_browser_engine
            from core.browser.parser_base import ParserContext
            from ui.whatsapp_backup_prepare import evidence_root_for_device

            evidence_root = evidence_root_for_device(self.case_number, self.device_uid)
            if evidence_root is None:
                self.completed.emit(False, "No acquired evidence found for this device.")
                return

            if self.isInterruptionRequested():
                self.completed.emit(False, "Cancelled")
                return

            if not self.force_parse and _browser_data_loaded(
                self.case_number,
                self.device_uid,
                app_key=self.app_key,
                db_path=self.db_path,
            ):
                self.progress.emit(100, "Browser data ready", "Using indexed artifacts.")
                self.completed.emit(True, "")
                return

            def _progress(percent: int, status: str, detail: str = "") -> None:
                if self.isInterruptionRequested():
                    return
                self.progress.emit(percent, status, detail)

            engine = create_browser_engine(db_path=self.db_path)
            context = ParserContext(
                case_number=self.case_number,
                device_uid=self.device_uid,
                evidence_root=str(evidence_root),
                progress_callback=_progress,
            )

            parser_keys = [self.app_key] if self.app_key else [parser.app_key for parser in engine.list_registered_parsers()]
            processed = 0
            new_artifacts = 0
            last_error = ""
            for index, key in enumerate(parser_keys):
                if self.isInterruptionRequested():
                    self.completed.emit(False, "Cancelled")
                    return
                _progress(
                    10 + int(80 * index / max(1, len(parser_keys))),
                    f"Parsing {key.title()}",
                    "Reading browser databases…",
                )
                try:
                    result = engine.execute_parser(key, context, publish_timeline=False)
                    processed += int(result.get("sources_processed") or 0)
                    new_artifacts += int(result.get("new_artifacts") or 0)
                except Exception as exc:
                    last_error = str(exc)
                    continue

            if self.isInterruptionRequested():
                self.completed.emit(False, "Cancelled")
                return

            if processed == 0 and not _browser_data_loaded(
                self.case_number,
                self.device_uid,
                app_key=self.app_key,
                db_path=self.db_path,
            ):
                detail = last_error or (
                    "No browser databases were found. Install the connector app, grant permissions, "
                    "and re-run acquisition with the Browser Artifacts stage enabled."
                )
                self.completed.emit(False, detail)
                return
            self.progress.emit(100, "Browser data ready", "Indexed artifacts loaded.")
            self.completed.emit(True, "")
        except Exception as exc:
            self.completed.emit(False, str(exc))


def run_browser_prepare_async(
    parent: QWidget,
    *,
    case_number: str,
    device_uid: str,
    app_key: Optional[str] = None,
    db_path: Optional[str] = None,
    on_complete: Callable[[bool, str], None],
    progress_title: str = "Loading Browser Data",
    force_parse: bool = False,
) -> None:
    if not force_parse and _browser_data_loaded(case_number, device_uid, app_key=app_key, db_path=db_path):
        on_complete(True, "")
        return

    thread = BrowserPrepareThread(
        case_number,
        device_uid,
        app_key=app_key,
        db_path=db_path,
        force_parse=force_parse,
        parent=parent,
    )

    def _wrapped_complete(success: bool, message: str, cancelled: bool) -> None:
        if cancelled:
            return
        on_complete(success, message)

    run_cancellable_background_task(
        parent,
        title=progress_title,
        thread=thread,
        progress_signal=thread.progress,
        completed_signal=thread.completed,
        on_complete=_wrapped_complete,
    )
