from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, QThread, QObject, Signal, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.adb_manager import adb_manager, get_device_info, is_device_connected
from core.evidence_manager import EvidenceManager
from core.extraction_manager import ExtractionManager
from core.ui.acquisition_telemetry_queue import AcquisitionTelemetryQueue
from ui.acquisition_telemetry_controller import AcquisitionTelemetryController
from ui.qt_helpers import connect_queued
from database.case_manager import CaseManager, create_device_record, get_device_record, list_cases, load_case
from ui.acquisition_wizard import AcquisitionWizard
from ui.acquisition_completion_dialog import AcquisitionCompletionDialog, CompletionAction
from ui.acquisition_completion_pipeline import run_acquisition_completion_pipeline
from ui.acquisition_lifecycle import ACQUISITION_START, log_lifecycle
from ui.evidence_viewer_launcher import attach_evidence_viewer
from ui.device_resolver import resolve_device_uid
from ui.case_dialog import CaseDialog
from ui.conversation_viewer import ConversationViewer
from ui.messages_viewer import MessagesViewer
from ui.settings import SettingsView
from ui.timeline_viewer import TimelineViewer
from ui.calls_viewer import CallsViewer
from ui.browser_viewer import BrowserViewer
from ui.contacts_viewer import ContactsViewer
from ui.forensic_sidebar import ForensicSidebar
from ui.fullscreen_media_overlay import FullscreenMediaOverlay
from ui.pages.applications_hub import ApplicationsHubPage
from ui.pages.acquisition_hub import AcquisitionHubPage
from ui.pages.cases_hub import CasesHubPage
from ui.pages.calls_hub import CallsHubPage
from ui.pages.browser_hub import BrowserHubPage
from ui.pages.contacts_hub import ContactsHubPage
from ui.pages.device_hub import DeviceHubPage
from ui.pages.evidence_hub import EvidenceHubPage
from ui.pages.messages_hub import MessagesHubPage
from ui.pages.mail_hub import MailHubPage
from ui.workspace_nav import WorkspaceNavigator
from ui.evidence_hub_counts import compute_evidence_hub_counts
from ui.workspace_loading import WorkspaceLoadController, WorkspaceLoadingOverlay
from ui.mail_viewer import MailViewer
from ui.reports_view import ReportsView
from ui.branding import VISIBLE_APP_TAGLINE, VISIBLE_WINDOW_TITLE, window_title
from ui.developer_signature import BrandTitleLabel
from core.debug.resume_info import build_resume_information
from core.debug.connector_resume import build_connector_crash_information
from ui.connector_prompts import prompt_connector_crash_recovery
from core.debug.safe_ui import safe_slot


def get_airplane_mode_status():
    """Queries the device for Airplane Mode status using ADB."""
    try:
        output = adb_manager.run_adb(["shell", "settings", "get", "global", "airplane_mode_on"])
        if isinstance(output, bytes):
            output = output.decode("utf-8").strip()
        elif isinstance(output, str):
            output = output.strip()

        if output == "1":
            return "ON"
        if output == "0":
            return "OFF"
    except Exception:
        pass
    return "UNKNOWN"


def get_usb_debugging_status():
    """Checks whether ADB debugging is enabled on the device."""
    try:
        output = adb_manager.run_adb(["shell", "settings", "get", "global", "adb_enabled"])
        if isinstance(output, bytes):
            output = output.decode("utf-8").strip()
        elif isinstance(output, str):
            output = output.strip()

        if output == "1":
            return "ENABLED"
        if output == "0":
            return "DISABLED"
    except Exception:
        pass
    return "UNKNOWN"


def get_screen_lock_status():
    """Best-effort screen lock detection via ADB dumpsys output."""
    try:
        output = adb_manager.run_adb(["shell", "dumpsys", "activity", "activities"])
        if isinstance(output, bytes):
            output = output.decode("utf-8")
        elif not isinstance(output, str):
            output = str(output)

        lowered = output.lower()
        if "mscreenlocked=true" in lowered or "mkeyguardshowing=true" in lowered:
            return "LOCKED"
        if "mscreenlocked=false" in lowered or "mkeyguardshowing=false" in lowered:
            return "UNLOCKED"
    except Exception:
        pass
    return "UNKNOWN"


class StatusRow(QWidget):
    def __init__(self, label_text, parent=None):
        super().__init__(parent)
        self.dot = QLabel(self)
        self.dot.setObjectName("status-dot")
        self.dot.setProperty("status", "idle")
        self.text = QLabel(label_text)
        self.text.setObjectName("info-value")
        self.detail = QLabel("Not checked")
        self.detail.setObjectName("muted")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.dot)
        layout.addWidget(self.text)
        layout.addStretch()
        layout.addWidget(self.detail)

    def set_status(self, status, detail):
        self.dot.setProperty("status", status)
        self.dot.style().unpolish(self.dot)
        self.dot.style().polish(self.dot)
        self.detail.setText(detail)


class AcquisitionWorker(QObject):
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, manager, telemetry_queue: AcquisitionTelemetryQueue):
        super().__init__()
        self.manager = manager
        self.telemetry_queue = telemetry_queue

    def run(self):
        try:
            queue = self.telemetry_queue
            self.manager.set_progress_callback(lambda v, d: queue.push_progress(v, d))
            self.manager.set_telemetry_callback(queue.push_telemetry)
            self.manager.set_log_callback(queue.push_log)
            result = self.manager.run_full_acquisition()
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class DashboardWindow(QMainWindow):
    def __init__(self, case_data=None):
        super().__init__()
        self.setWindowTitle(VISIBLE_WINDOW_TITLE)
        self.resize(1440, 860)
        self.setMinimumSize(1180, 720)
        self.current_case = case_data.get("case_number") if case_data else None
        self.case_data = case_data or {}
        self.device_connected = False
        self.current_device = None
        self.current_device_info = {}
        self.evidence_manager = EvidenceManager()
        self.summary_files_value = QLabel("0")
        self.summary_folders_value = QLabel("0")
        self.summary_size_value = QLabel("0 B")
        self.summary_hashes_value = QLabel("0")
        self.evidence_count_value = QLabel("0")
        self.evidence_size_value = QLabel("0 B")
        self.hash_count_value = QLabel("0")
        self.category_count_value = QLabel("0")
        self.sidebar: Optional[ForensicSidebar] = None
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(5000)
        self.refresh_timer.timeout.connect(self.refresh_device_status)
        self.acquisition_thread = None
        self.acquisition_worker = None
        self._telemetry_queue: Optional[AcquisitionTelemetryQueue] = None
        self._telemetry_controller: Optional[AcquisitionTelemetryController] = None
        self._pending_device_root = None
        self.evidence_viewer = None
        self._evidence_explorer_host: Optional[QWidget] = None
        self.timeline_viewer = None
        self._timeline_host_layout: Optional[QVBoxLayout] = None
        self._active_wizard = None
        self._embedded_contacts_viewer: Optional[ContactsViewer] = None
        self._embedded_calls_viewer: Optional[CallsViewer] = None
        self._calls_data_by_app: Dict[str, list] = {}
        self._build_ui()
        self.refresh_timer.start()
        self.check_device()
        self._restore_saved_device_context()
        self._refresh_resume_banner()
        self._load_existing_acquisition_summary()
        self._check_connector_crash_recovery()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        screen = QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            self.resize(min(self.width(), available.width()), min(self.height(), available.height()))
            self.move(
                available.x() + max(0, (available.width() - self.width()) // 2),
                available.y() + max(0, (available.height() - self.height()) // 2),
            )

    def _refresh_resume_banner(self) -> None:
        if not self.current_case:
            self.resume_banner.setVisible(False)
            return
        case_path = self._build_case_path()
        device_id = self.current_device or "device_1"
        device_root = case_path / "devices" / device_id
        info = build_resume_information(device_root)
        if not info:
            self.resume_banner.setVisible(False)
            return
        self.resume_banner.setText(
            "\n".join(
                [
                    info.get("message", "Previous acquisition terminated unexpectedly."),
                    f"Last completed stage: {info.get('last_completed_stage') or '—'}",
                    f"Last collector: {info.get('last_collector') or '—'}",
                    f"Evidence recovered: {info.get('evidence_recovered', 0)} files",
                    "Resume available — start acquisition again to continue from the last checkpoint.",
                ]
            )
        )
        self.resume_banner.setVisible(True)

    def _check_connector_crash_recovery(self) -> None:
        if not self.current_case or not self.device_connected:
            return
        case_path = self._build_case_path()
        device_id = self.current_device or "device_1"
        device_root = case_path / "devices" / device_id
        info = build_connector_crash_information(device_root, adb_manager.run_adb)
        if not info or not info.get("connector_still_installed"):
            return

        choice = prompt_connector_crash_recovery(self)
        if choice == "remove":
            manager = ExtractionManager(
                adb_manager=adb_manager,
                case_path=str(case_path),
                device_id=device_id,
                case_number=self.current_case,
            )
            result = manager.remove_connector_after_crash("remove")
            if result.get("connector_removed"):
                self._append_log("[INFO] MFT-Pro Connector removed after incomplete acquisition.")
            else:
                self._append_log(f"[WARNING] Connector removal failed: {result.get('error', 'unknown')}")
        elif choice == "resume":
            self._append_log("[INFO] Resume acquisition — reopening Intelligent Acquisition Manager.")
            self.acquire_device()

    def _build_ui(self):
        central_widget = QWidget(self)
        self.setCentralWidget(central_widget)

        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(18, 18, 18, 18)
        main_layout.setSpacing(18)

        self.sidebar = self._create_sidebar()
        main_layout.addWidget(self.sidebar)

        workspace_shell = QWidget(self)
        workspace_layout = QVBoxLayout(workspace_shell)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(0)

        self.navigator = WorkspaceNavigator(workspace_shell)
        workspace_layout.addWidget(self.navigator, stretch=1)

        self.fullscreen_overlay = FullscreenMediaOverlay(workspace_shell)
        self.fullscreen_overlay.setParent(workspace_shell)

        self.loading_overlay = WorkspaceLoadingOverlay(workspace_shell)
        self.loading_overlay.setParent(workspace_shell)
        self.load_controller = WorkspaceLoadController(self.loading_overlay)

        self.dashboard_page = self._create_dashboard_page()
        self.device_hub = DeviceHubPage(workspace_shell)
        self.acquisition_hub = AcquisitionHubPage(workspace_shell)
        self.evidence_hub = EvidenceHubPage(workspace_shell)
        self.evidence_explorer_host = QWidget(workspace_shell)
        self._evidence_explorer_layout = QVBoxLayout(self.evidence_explorer_host)
        self._evidence_explorer_layout.setContentsMargins(0, 0, 0, 0)
        self.timeline_host = QWidget(workspace_shell)
        self._timeline_host_layout = QVBoxLayout(self.timeline_host)
        self._timeline_host_layout.setContentsMargins(0, 0, 0, 0)
        self.applications_hub = ApplicationsHubPage(workspace_shell)
        self.messages_hub = MessagesHubPage(workspace_shell)
        self.contacts_hub = ContactsHubPage(workspace_shell)
        self.calls_hub = CallsHubPage(workspace_shell)
        self.browser_hub = BrowserHubPage(workspace_shell)
        self.mail_hub = MailHubPage(workspace_shell)
        self.reports_page = ReportsView(self.case_data, workspace_shell)
        self.cases_hub = CasesHubPage(workspace_shell)
        self.settings_page = SettingsView(workspace_shell)

        for page_id, widget in (
            ("dashboard", self.dashboard_page),
            ("device", self.device_hub),
            ("acquisition", self.acquisition_hub),
            ("evidence_hub", self.evidence_hub),
            ("evidence_category", self.evidence_explorer_host),
            ("timeline", self.timeline_host),
            ("applications", self.applications_hub),
            ("messages", self.messages_hub),
            ("contacts", self.contacts_hub),
            ("calls", self.calls_hub),
            ("browser", self.browser_hub),
            ("mail", self.mail_hub),
            ("reports", self.reports_page),
            ("cases", self.cases_hub),
            ("settings", self.settings_page),
        ):
            self.navigator.register_page(page_id, widget)

        self.evidence_hub.category_selected.connect(self._on_evidence_hub_category)
        self.acquisition_hub.logical_requested.connect(self.acquire_device)
        self.acquisition_hub.filesystem_requested.connect(self.acquire_device)
        self.acquisition_hub.physical_requested.connect(
            lambda: QMessageBox.information(
                self,
                "Physical Extraction",
                "Physical extraction is not supported in this release.",
            )
        )
        self.messages_hub.app_open_requested.connect(self._open_messaging_app)
        self.calls_hub.app_open_requested.connect(self._open_calls_app)
        self.browser_hub.app_open_requested.connect(self._open_browser_app)
        self.mail_hub.import_requested.connect(self._import_mail_evidence)
        self.mail_hub.import_folder_requested.connect(self._import_mail_folder)
        self.mail_hub.import_path_requested.connect(self._import_mail_path)
        self.mail_hub.viewer_requested.connect(lambda: self._open_mail_viewer())
        self.mail_hub.open_source_requested.connect(lambda key: self._open_mail_viewer(import_key=key))
        self.cases_hub.new_case_requested.connect(self.open_case_dialog)
        self.cases_hub.open_case_requested.connect(self._open_recent_cases_dialog)
        self.cases_hub.close_case_requested.connect(self._close_current_case)
        self.cases_hub.refresh_integrity_requested.connect(self._refresh_case_integrity)
        self.cases_hub.export_case_requested.connect(self._export_case_from_hub)
        self.navigator.navigated.connect(self._on_workspace_navigated)

        self.navigator.replace_root("dashboard", "Dashboard")
        main_layout.addWidget(workspace_shell, stretch=1)
        self._wire_workspace_providers()
        if self.current_case:
            QTimer.singleShot(300, self._refresh_evidence_counts_async)

    def _create_sidebar(self) -> ForensicSidebar:
        sidebar = ForensicSidebar(self)
        sidebar.navigation_requested.connect(self._on_sidebar_navigation)
        if self.current_case:
            sidebar.set_footer(f"Case: {self.current_case}")
        return sidebar

    def _on_sidebar_navigation(self, nav_id: str) -> None:
        """Route minimal sidebar — everything stays in the workspace."""
        if self.load_controller.is_active:
            return
        routes = {
            "dashboard": ("dashboard", "Dashboard", "Loading dashboard…"),
            "device": ("device", "Device", "Loading device information…"),
            "acquisition": ("acquisition", "Acquisition", "Loading acquisition workspace…"),
            "evidence": ("evidence_hub", "Evidence Explorer", "Loading evidence explorer…"),
            "cases": ("cases", "Cases", "Loading cases…"),
            "settings": ("settings", "Settings", "Loading settings…"),
        }
        if nav_id not in routes:
            return
        page_id, title, loading_msg = routes[nav_id]

        def _open() -> None:
            self.navigator.replace_root(page_id, title)
            self._sync_sidebar_for_page(page_id)
            if nav_id == "evidence":
                QTimer.singleShot(0, self._refresh_evidence_counts_async)
            elif nav_id == "cases":
                self.cases_hub.refresh(current_case=self.current_case)
            elif nav_id == "acquisition":
                self.acquisition_hub.refresh_logs()

        self.load_controller.run_deferred(loading_msg, _open)

    def _refresh_evidence_counts_async(self) -> None:
        if not self.current_case:
            return
        self.evidence_hub.set_counts_status("Updating counts…")
        case_number = self.current_case
        device_uid = self._effective_device_id()
        cases_root = Path(__file__).resolve().parent.parent / "cases"

        def _worker() -> Dict[str, int]:
            return compute_evidence_hub_counts(
                case_number=case_number,
                device_uid=device_uid,
                cases_root=cases_root,
            )

        def _apply(counts: Dict[str, int]) -> None:
            self.evidence_hub.apply_counts(counts or {})

        def _on_error(_message: str) -> None:
            self.evidence_hub.set_counts_status("Counts unavailable")

        self.load_controller.run_background(
            "Updating evidence counts…",
            _worker,
            _apply,
            on_error=_on_error,
            show_overlay=False,
            timeout_ms=120_000,
        )

    def _refresh_contacts_async(self) -> None:
        if not self.current_case or self._embedded_contacts_viewer is None:
            return
        case_number = self.current_case
        device_uid = self._effective_device_id()
        viewer = self._embedded_contacts_viewer

        def _worker():
            from ui.contacts_viewer import load_contacts_payload

            return load_contacts_payload(case_number, device_uid)

        def _apply(result) -> None:
            contacts, calls = result
            viewer.apply_loaded_data(contacts, calls)

        self.load_controller.run_background(
            "Loading contacts and call history…",
            _worker,
            _apply,
            timeout_ms=120_000,
        )

    def _sync_sidebar_for_page(self, page_id: str) -> None:
        if self.sidebar is None:
            return
        sidebar_map = {
            "dashboard": "dashboard",
            "device": "device",
            "acquisition": "acquisition",
            "evidence_hub": "evidence",
            "evidence_category": "evidence",
            "timeline": "evidence",
            "applications": "evidence",
            "messages": "evidence",
            "contacts": "evidence",
            "calls": "evidence",
            "browser": "evidence",
            "mail": "evidence",
            "reports": "dashboard",
            "cases": "cases",
            "settings": "settings",
        }
        nav_id = sidebar_map.get(page_id, "dashboard")
        self.sidebar._set_active(nav_id)

    def _on_evidence_hub_category(self, category: str, source: object) -> None:
        if self.load_controller.is_active:
            return
        if category == "messages_hub":
            self.load_controller.run_deferred("Opening messages…", lambda: self.navigator.push("messages", "Messages"))
            return
        if category == "calls_hub":
            self._open_calls_hub()
            return
        if category == "timeline":
            self._open_embedded_timeline()
            return
        if category == "applications":
            self._open_applications_hub()
            return
        if category == "contacts_hub":
            self._open_contacts_hub()
            return
        if category == "browser_hub":
            self._open_browser_hub()
            return
        if category == "mail_hub":
            self._open_mail_hub()
            return
        label = category.replace("_", " ").title()
        self._open_embedded_evidence(category, source if isinstance(source, str) else None, title=label)

    def _open_contacts_hub(self) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open or create a case first.")
            return
        case_number = self.current_case
        device_uid = self._effective_device_id()

        def _open() -> None:
            from ui.contacts_viewer import load_contacts_payload

            self.contacts_hub.ensure_loaded()
            self.navigator.push("contacts", "Contacts")

            def _load() -> None:
                contacts, calls = load_contacts_payload(case_number, device_uid)
                if self._embedded_contacts_viewer is not None:
                    self._embedded_contacts_viewer.apply_loaded_data(contacts, calls)

            QTimer.singleShot(0, _load)

        self.load_controller.run_deferred("Opening contacts…", _open)

    def _open_calls_hub(self) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open or create a case first.")
            return
        self.load_controller.run_deferred("Opening calls…", lambda: self.navigator.push("calls", "Calls"))

    def _open_browser_hub(self) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open or create a case first.")
            return
        self.load_controller.run_deferred("Opening browser…", lambda: self.navigator.push("browser", "Browser"))

    def _browser_app_title(self, app_key: str) -> str:
        titles = {
            "all": "All Browsers",
            "chrome": "Google Chrome",
            "firefox": "Firefox",
            "edge": "Microsoft Edge",
            "brave": "Brave",
            "samsung_internet": "Samsung Internet",
        }
        return titles.get(app_key, app_key.replace("_", " ").title())

    def _show_browser_app(self, app_key: str) -> None:
        title = self._browser_app_title(app_key)
        self._embed_browser_viewer()
        self.browser_hub.show_browser(app_key)
        self.navigator.push("browser", title, params={"app": app_key})

    def _open_browser_app(self, app_key: str) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open a case first.")
            return

        from ui.browser_prepare_worker import run_browser_prepare_async

        title = self._browser_app_title(app_key)
        parse_key = None if app_key == "all" else app_key

        def _on_prepared(ready: bool, message: str) -> None:
            if not ready:
                if message:
                    QMessageBox.warning(self, f"{title} Unavailable", message)
                return
            self.load_controller.run_deferred(
                f"Loading {title}…",
                lambda: self._show_browser_app(app_key),
            )

        run_browser_prepare_async(
            self,
            case_number=self.current_case,
            device_uid=self.current_device or "",
            app_key=parse_key,
            on_complete=_on_prepared,
            progress_title=f"Loading {title}",
        )

    def _embed_browser_viewer(self) -> None:
        if not self.current_case:
            return

        def _factory(app_key: str) -> QWidget:
            return BrowserViewer(
                self.current_case,
                self._effective_device_id(),
                app_key=app_key,
            )

        self.browser_hub.set_viewer_factory(_factory)

    def _open_mail_hub(self) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open or create a case first.")
            return

        def _open() -> None:
            self._refresh_mail_hub_sources()
            self.navigator.push("mail", "Mail Investigation")

        self.load_controller.run_deferred("Opening mail investigation…", _open)

    def _refresh_mail_hub_sources(self) -> None:
        from core.mail.engine import MailInvestigationEngine

        engine = MailInvestigationEngine(self.current_case)
        sources = engine.list_import_sources()
        self.mail_hub.set_import_sources(sources, total_count=engine.message_count())

    def _open_mail_viewer(self, *, import_key: Optional[str] = None) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open a case first.")
            return
        self._mail_view_import_key = import_key

        def _show() -> None:
            params = {"viewer": True}
            if import_key:
                params["import_key"] = import_key
            self._embed_mail_viewer(import_key=import_key)
            self.navigator.push("mail", "Mail Viewer", params=params)
            self.mail_hub.show_viewer()

        self.load_controller.run_deferred("Opening mail viewer…", _show)

    def _embed_mail_viewer(self, import_key: Optional[str] = None) -> None:
        if not self.current_case:
            return
        key = import_key if import_key is not None else getattr(self, "_mail_view_import_key", None)

        def _factory() -> QWidget:
            viewer = MailViewer(
                self.current_case,
                device_uid=self._effective_device_id() or "mail_import",
                import_key=key,
            )
            viewer.import_more_requested.connect(self._import_mail_evidence)
            return viewer

        self.mail_hub.set_viewer_factory(_factory)

    def _import_mail_evidence(self) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open a case first.")
            return
        from ui.mail_import_dialog import pick_mail_file

        path = pick_mail_file(self)
        if not path:
            return
        self._import_mail_path(path)

    def _import_mail_folder(self) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open a case first.")
            return
        from ui.mail_import_dialog import pick_mail_folder

        folder = pick_mail_folder(self)
        if not folder:
            return
        self._import_mail_path(folder)

    def _import_mail_path(self, path: str) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open a case first.")
            return
        if not path:
            return
        from ui.mail_import_worker import run_mail_import_async

        def _on_complete(success: bool, message: str) -> None:
            self._refresh_mail_hub_sources()
            if success:
                QMessageBox.information(self, "Mail Import Complete", message)
                self.navigator.push("mail", "Mail Investigation")
            elif message:
                QMessageBox.warning(self, "Mail Import", message)

        run_mail_import_async(
            self,
            case_number=self.current_case,
            source_path=path,
            device_uid=self._effective_device_id() or "mail_import",
            on_complete=_on_complete,
            show_success_dialog=False,
        )

    def _calls_app_title(self, app_key: str) -> str:
        titles = {
            "phone": "Phone",
            "whatsapp": "WhatsApp",
            "telegram": "Telegram",
            "signal": "Signal",
            "messenger": "Messenger",
            "instagram": "Instagram",
            "all": "All Calls",
        }
        return titles.get(app_key, app_key.replace("_", " ").title())

    def _load_calls_for_app(self, app_key: str) -> list:
        from core.device.calls_loader import load_calls_for_app
        from database.case_manager import CaseManager

        evidence_root = (
            CaseManager().cases_root
            / self.current_case
            / "devices"
            / (self._effective_device_id() or "")
            / "evidence"
        )
        if not evidence_root.exists():
            return []
        return load_calls_for_app(
            evidence_root,
            case_number=self.current_case,
            device_uid=self._effective_device_id(),
            app_key=app_key,
        )

    def _show_calls_app(self, app_key: str) -> None:
        title = self._calls_app_title(app_key)
        self._calls_data_by_app[app_key] = self._load_calls_for_app(app_key)
        self._embed_calls_viewer()
        self.calls_hub.show_calls(app_key)
        self.navigator.push("calls", title, params={"app": app_key})

    def _open_calls_app(self, app_key: str) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open a case first.")
            return

        if app_key == "phone":
            self.load_controller.run_deferred(
                "Loading phone call logs…",
                lambda: self._show_calls_app("phone"),
            )
            return

        if app_key == "whatsapp":
            from ui.whatsapp_prepare_worker import run_whatsapp_prepare_async

            def _on_prepared(ready: bool, message: str) -> None:
                if not ready:
                    return
                self.load_controller.run_deferred(
                    "Loading WhatsApp calls…",
                    lambda: self._show_calls_app("whatsapp"),
                )

            run_whatsapp_prepare_async(
                self,
                case_number=self.current_case,
                device_uid=self.current_device or "",
                on_complete=_on_prepared,
                progress_title="Loading WhatsApp Calls",
                show_success_dialog=False,
            )
            return

        supported = {"telegram", "signal", "messenger", "instagram"}
        if app_key in supported:
            from ui.messaging_prepare_worker import run_messaging_prepare_async

            title = self._calls_app_title(app_key)

            def _on_prepared(ready: bool, message: str) -> None:
                if not ready:
                    if message:
                        QMessageBox.warning(self, f"{title} Calls Unavailable", message)
                    return
                self.load_controller.run_deferred(
                    f"Loading {title} calls…",
                    lambda: self._show_calls_app(app_key),
                )

            run_messaging_prepare_async(
                self,
                case_number=self.current_case,
                device_uid=self.current_device or "",
                app_key=app_key,
                on_complete=_on_prepared,
                progress_title=f"Loading {title} Calls",
            )
            return

        QMessageBox.information(
            self,
            "Unsupported Source",
            f"{self._calls_app_title(app_key)} calls are not supported yet.",
        )

    def _embed_calls_viewer(self) -> None:
        if not self.current_case:
            return

        def _factory(app_key: str) -> QWidget:
            viewer = CallsViewer(
                self.current_case,
                self._effective_device_id(),
                app_key=app_key,
            )
            viewer.apply_loaded_data(self._calls_data_by_app.get(app_key, []))
            self._embedded_calls_viewer = viewer
            return viewer

        self.calls_hub.set_calls_host_factory(_factory)

    def _open_applications_hub(self) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open or create a case first.")
            return
        case_number = self.current_case
        device_uid = self._effective_device_id()

        def _open() -> None:
            from ui.pages.applications_hub import load_applications_entries

            evidence_root, entries = load_applications_entries(case_number, device_uid)
            self.applications_hub._case_number = case_number
            self.applications_hub._device_uid = device_uid
            self.applications_hub.apply_entries(evidence_root, entries)
            self.navigator.push("applications", "Applications")

        self.load_controller.run_deferred("Loading applications…", _open)

    def _open_embedded_timeline(self) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open or create a case first.")
            return

        def _open() -> None:
            if self.timeline_viewer is None:
                viewer = TimelineViewer(case_number=self.current_case, device_uid=self._effective_device_id())
                widget = viewer.detach_workspace_widget()
                self._timeline_host_layout.addWidget(widget, stretch=1)
                viewer.hide()
                self.timeline_viewer = viewer
            else:
                self.timeline_viewer.case_number = self.current_case
                self.timeline_viewer.device_uid = self._effective_device_id()
                self.timeline_viewer.refresh()
            self.navigator.push("timeline", "Timeline")

        self.load_controller.run_deferred("Loading timeline…", _open)

    def _open_embedded_evidence(
        self,
        category: str,
        source: Optional[str],
        *,
        title: str,
    ) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open or create a case first.")
            return

        def _open() -> None:
            viewer, ok = attach_evidence_viewer(
                self,
                self._evidence_explorer_layout,
                case_number=self.current_case,
                device_uid=self._effective_device_id(),
                focus_category=category,
                focus_source=source,
                existing_viewer=self.evidence_viewer,
            )
            if ok and viewer is not None:
                self.evidence_viewer = viewer
                if viewer.device_uid:
                    self.current_device = viewer.device_uid
                viewer.start_acquisition_requested.connect(self._handle_start_acquisition_from_viewer)
                viewer.open_fullscreen_requested.connect(self._show_fullscreen_preview)
                self.navigator.push("evidence_category", title, params={"category": category, "source": source})

        self.load_controller.run_deferred(f"Loading {title}…", _open)

    def _show_fullscreen_preview(self, record: dict, neighbors: object) -> None:
        device_root = None
        if self.evidence_viewer is not None:
            device_root = self.evidence_viewer._device_root()
        neighbor_list = list(neighbors) if neighbors else [record]
        self.fullscreen_overlay.show_record(record, neighbors=neighbor_list, device_root=device_root)
        self.fullscreen_overlay.resize_to_parent()

    def _messaging_app_title(self, app_key: str) -> str:
        titles = {
            "whatsapp": "WhatsApp",
            "telegram": "Telegram",
            "signal": "Signal",
            "messenger": "Messenger",
            "instagram": "Instagram",
            "sms": "SMS / MMS",
        }
        return titles.get(app_key, app_key.replace("_", " ").title())

    def _show_messaging_app(self, app_key: str) -> None:
        title = self._messaging_app_title(app_key)
        self._embed_conversation_viewer()
        self.messages_hub.show_conversation(app_key)
        self.navigator.push("messages", title, params={"app": app_key})

    def _open_messaging_app(self, app_key: str) -> None:
        if not self.current_case:
            QMessageBox.warning(self, "No Case", "Open a case first.")
            return

        if app_key == "sms":
            self.load_controller.run_deferred(
                "Opening SMS…",
                lambda: self._show_messaging_app("sms"),
            )
            return

        if app_key == "whatsapp":
            from ui.whatsapp_prepare_worker import run_whatsapp_prepare_async

            def _on_prepared(ready: bool, message: str) -> None:
                if not ready:
                    return
                self._show_messaging_app("whatsapp")

            run_whatsapp_prepare_async(
                self,
                case_number=self.current_case,
                device_uid=self.current_device or "",
                on_complete=_on_prepared,
                progress_title="Loading Conversations",
                show_success_dialog=False,
            )
            return

        supported = {"telegram", "signal", "messenger", "instagram"}
        if app_key in supported:
            from ui.messaging_prepare_worker import run_messaging_prepare_async

            title = self._messaging_app_title(app_key)

            def _on_prepared(ready: bool, message: str) -> None:
                if not ready:
                    if message:
                        QMessageBox.warning(self, f"{title} Unavailable", message)
                    return
                self._show_messaging_app(app_key)

            run_messaging_prepare_async(
                self,
                case_number=self.current_case,
                device_uid=self.current_device or "",
                app_key=app_key,
                on_complete=_on_prepared,
                progress_title=f"Loading {title}",
            )
            return

        QMessageBox.information(
            self,
            "Unsupported App",
            f"{self._messaging_app_title(app_key)} is not supported yet.",
        )

    def _embed_conversation_viewer(self) -> None:
        if not self.current_case:
            return

        def _factory(app_key: str) -> QWidget:
            if app_key == "sms":
                viewer = MessagesViewer(
                    case_number=self.current_case,
                    device_uid=self._effective_device_id(),
                )
                widget = viewer.takeCentralWidget()
                viewer.hide()
                return widget or QLabel("SMS viewer unavailable.")

            viewer = ConversationViewer(
                case_number=self.current_case,
                device_uid=self._effective_device_id(),
                focus_app_key=app_key,
            )
            widget = viewer.takeCentralWidget()
            viewer.hide()
            self.conversation_viewer = viewer
            return widget or QLabel("Conversation viewer unavailable.")

        self.messages_hub.set_conversation_host_factory(_factory)

    def _wire_workspace_providers(self) -> None:
        self.cases_hub.set_case_list_provider(list_cases)
        self.cases_hub.set_integrity_provider(lambda case_number: CaseManager().get_case_integrity(case_number))
        self.cases_hub.refresh(current_case=self.current_case)
        self.evidence_hub.set_count_provider(self._evidence_category_counts)
        self.contacts_hub.set_view_factory(self._build_contacts_widget)
        self.acquisition_hub.set_log_provider(lambda: self.logs.toPlainText() if hasattr(self, "logs") else "")
        self._embed_mail_viewer()

    def _refresh_case_integrity(self, case_number: str) -> None:
        def _worker():
            return CaseManager().refresh_case_integrity(case_number)

        def _apply(integrity: dict) -> None:
            self.cases_hub.show_integrity_for_case(case_number, integrity)
            QMessageBox.information(
                self,
                "Case Integrity Updated",
                f"Case {case_number}\n\nMD5: {integrity.get('case_md5')}\nSHA-1: {integrity.get('case_sha1')}\n"
                f"Evidence files: {integrity.get('evidence_count', 0):,}",
            )

        def _on_error(message: str) -> None:
            QMessageBox.warning(self, "Integrity Update Failed", message)

        self.load_controller.run_background(
            f"Computing hashes for {case_number}…",
            _worker,
            _apply,
            on_error=_on_error,
            timeout_ms=300_000,
        )

    def _export_case_from_hub(self, case_number: str) -> None:
        from PySide6.QtWidgets import QFileDialog

        from core.reporting.case_export import CaseExportService
        from ui.evidence_export_dialog import EvidenceExportDialog

        dialog = EvidenceExportDialog(
            available_scopes=[EvidenceExportDialog.SCOPE_ENTIRE_CASE],
            default_scope=EvidenceExportDialog.SCOPE_ENTIRE_CASE,
            title=f"Export Case {case_number}",
            parent=self,
        )
        if dialog.exec() != dialog.DialogCode.Accepted:
            return
        fmt = dialog.selected_format()
        service = CaseExportService()
        default_path = service.default_export_path(case_number, fmt)
        filter_map = {
            "csv": "CSV Files (*.csv)",
            "excel": "Excel Files (*.xlsx)",
            "pdf": "PDF Files (*.pdf)",
        }
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Case",
            str(default_path),
            filter_map.get(fmt, "All Files (*.*)"),
        )
        if not path:
            return
        export_path = Path(path)

        def _worker() -> int:
            return service.export(
                case_number,
                export_path,
                fmt,
                device_uid=None,
                title=f"Case Export — {case_number}",
            )

        def _apply(count: int) -> None:
            QMessageBox.information(self, "Export Complete", f"Exported {count:,} evidence record(s) to:\n{export_path}")

        def _on_error(message: str) -> None:
            QMessageBox.warning(self, "Export Failed", message)

        self.load_controller.run_background(
            f"Exporting case {case_number}…",
            _worker,
            _apply,
            on_error=_on_error,
            timeout_ms=300_000,
        )

    def _build_contacts_widget(self) -> QWidget:
        if not self.current_case:
            host = QLabel("Open a case to view contacts.")
            host.setObjectName("muted")
            return host
        viewer = ContactsViewer(
            self.current_case,
            self._effective_device_id(),
            embedded=True,
            load_on_init=False,
        )
        self._embedded_contacts_viewer = viewer
        widget = viewer.takeCentralWidget()
        viewer.hide()
        return widget or QLabel("Contacts unavailable.")

    def _evidence_category_counts(self) -> Dict[str, int]:
        if not self.current_case:
            return {}
        try:
            cases_root = Path(__file__).resolve().parent.parent / "cases"
            return compute_evidence_hub_counts(
                case_number=self.current_case,
                device_uid=self._effective_device_id(),
                cases_root=cases_root,
            )
        except Exception:
            return {}

    def _on_workspace_navigated(self, page_id: str, params: dict) -> None:
        self._sync_sidebar_for_page(page_id)
        if page_id == "messages" and not params.get("app"):
            self.messages_hub.show_app_picker()
        if page_id == "calls" and not params.get("app"):
            self.calls_hub.show_app_picker()
        if page_id == "browser" and not params.get("app"):
            self.browser_hub.show_app_picker()
        if page_id == "mail":
            if params.get("viewer"):
                import_key = params.get("import_key")
                self._embed_mail_viewer(import_key=import_key)
                self.mail_hub.show_viewer()
            else:
                self._refresh_mail_hub_sources()
                self.mail_hub.show_picker()
        if page_id == "evidence_hub":
            QTimer.singleShot(0, self._refresh_evidence_counts_async)
        if page_id == "cases":
            self.cases_hub.refresh(current_case=self.current_case)
        if page_id == "acquisition":
            self.acquisition_hub.refresh_logs()
        if hasattr(self, "fullscreen_overlay"):
            self.fullscreen_overlay.resize_to_parent()
        if hasattr(self, "loading_overlay"):
            self.loading_overlay.resize_to_parent()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "fullscreen_overlay"):
            self.fullscreen_overlay.resize_to_parent()
        if hasattr(self, "loading_overlay"):
            self.loading_overlay.resize_to_parent()

    def _open_evidence_scope(self, category: str, source: Optional[str] = None) -> None:
        title = "All Evidence" if category == "all" else category.replace("_", " ").title()
        self.navigator.replace_root("evidence_hub", "Evidence Explorer")
        self._open_embedded_evidence(category, source, title=title)

    def _navigate_dashboard(self) -> None:
        self.navigator.replace_root("dashboard", "Dashboard")
        if self.sidebar is not None:
            self.sidebar._set_active("dashboard")

    def _open_recent_cases_dialog(self) -> None:
        cases = list_cases()
        if not cases:
            QMessageBox.information(self, "No Cases Found", "No previous cases were found.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Open Case")
        dialog.resize(480, 360)
        layout = QVBoxLayout(dialog)
        list_widget = QListWidget(dialog)
        for case in cases:
            case_number = case.get("case_number", "Unknown")
            case_name = case.get("case_name", "Unknown")
            item = QListWidgetItem(f"{case_number} — {case_name}")
            item.setData(Qt.ItemDataRole.UserRole, case_number)
            list_widget.addItem(item)
        layout.addWidget(list_widget)

        open_btn = QPushButton("Open Selected Case")
        open_btn.setObjectName("primary-btn")

        def _open_selected() -> None:
            current = list_widget.currentItem()
            if not current:
                QMessageBox.warning(dialog, "No Selection", "Please select a case.")
                return
            case_number = current.data(Qt.ItemDataRole.UserRole)
            case_row = load_case(case_number) or {}
            self.current_case = case_number
            self.case_data = case_row
            if self.sidebar is not None:
                self.sidebar.set_footer(f"Case: {case_number}")
            self._restore_saved_device_context()
            self._refresh_resume_banner()
            self._load_existing_acquisition_summary()
            self._update_extraction_button_state()
            dialog.accept()

        open_btn.clicked.connect(_open_selected)
        layout.addWidget(open_btn)
        dialog.exec()

    def _close_current_case(self) -> None:
        if not self.current_case:
            QMessageBox.information(self, "Close Case", "No case is currently open.")
            return
        answer = QMessageBox.question(
            self,
            "Close Case",
            f"Close case '{self.current_case}' in this workspace?\n\nAcquisition data on disk is preserved.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.current_case = None
        self.case_data = {}
        if self.sidebar is not None:
            self.sidebar.set_footer("Investigation workspace")
        self._navigate_dashboard()
        self._update_extraction_button_state()

    def _show_tool_placeholder(self, title: str, description: str) -> None:
        QMessageBox.information(self, title, f"{description}\n\nThis tool will be integrated in a future release.")

    def _create_dashboard_page(self):
        scroll_area = QScrollArea(self)
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        header = QHBoxLayout()
        title_block = QVBoxLayout()
        title = BrandTitleLabel(size_pt=28)
        subtitle = QLabel(f"{VISIBLE_APP_TAGLINE} — case status, device checks, and everyday investigation tools.")
        subtitle.setObjectName("subtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        header.addLayout(title_block)
        header.addStretch()
        self.check_device_btn = QPushButton("Connect Device")
        self.check_device_btn.clicked.connect(self.check_device)
        header.addWidget(self.check_device_btn)
        layout.addLayout(header)

        layout.addWidget(self._create_workspace_shortcuts_card())

        top_grid = QGridLayout()
        top_grid.setHorizontalSpacing(16)
        top_grid.setVerticalSpacing(16)
        top_grid.addWidget(self._create_case_info_card(), 0, 0)
        top_grid.addWidget(self._create_status_card(), 0, 1)
        top_grid.addWidget(self._create_device_info_card(), 1, 0)
        top_grid.addWidget(self._create_results_card(), 1, 1)
        layout.addLayout(top_grid)

        layout.addWidget(self._create_acquisition_panel())
        layout.addStretch()
        scroll_area.setWidget(page)
        return scroll_area

    def _create_workspace_shortcuts_card(self):
        card = self._card("Investigation Workspace")
        row = QHBoxLayout()
        acquisition_btn = QPushButton("Device Acquisition")
        acquisition_btn.setObjectName("primary-btn")
        acquisition_btn.setMinimumHeight(44)
        acquisition_btn.clicked.connect(lambda: self.load_controller.run_deferred("Opening acquisition…", lambda: self.navigator.replace_root("acquisition", "Acquisition")))
        evidence_btn = QPushButton("Evidence Viewer")
        evidence_btn.setObjectName("action-btn")
        evidence_btn.setMinimumHeight(44)
        evidence_btn.clicked.connect(self.open_evidence_viewer)
        mail_btn = QPushButton("Mail Viewer")
        mail_btn.setObjectName("action-btn")
        mail_btn.setMinimumHeight(44)
        mail_btn.clicked.connect(self._open_mail_viewer)
        reports_btn = QPushButton("Reports")
        reports_btn.setMinimumHeight(44)
        reports_btn.clicked.connect(lambda: self.load_controller.run_deferred("Opening reports…", lambda: self.navigator.replace_root("reports", "Reports")))
        for button in (acquisition_btn, evidence_btn, mail_btn, reports_btn):
            row.addWidget(button)
        row.addStretch()
        card.layout().addLayout(row)
        return card

    def _create_case_info_card(self):
        card = self._card("Case Information")
        card_layout = card.layout()
        fields = [
            ("Case Number", self.case_data.get("case_number", "-")),
            ("Case Name", self.case_data.get("case_name", "-")),
            ("Examiner", self.case_data.get("examiner_name", "-")),
            ("Organization", self.case_data.get("organization", "-")),
            ("Created Date", self.case_data.get("created_at", "-")),
        ]
        for label_text, value_text in fields:
            card_layout.addLayout(self._info_row(label_text, value_text))
        return card

    def _create_status_card(self):
        card = self._card("Device Status")
        card_layout = card.layout()
        self.usb_status = StatusRow("USB Connected")
        self.adb_status = StatusRow("ADB Authorized")
        self.debug_status = StatusRow("USB Debugging")
        self.unlock_status = StatusRow("Screen Lock")
        self.airplane_status = StatusRow("Airplane Mode")
        for row in [
            self.usb_status,
            self.adb_status,
            self.debug_status,
            self.unlock_status,
            self.airplane_status,
        ]:
            card_layout.addWidget(row)
        return card

    def _create_device_info_card(self):
        card = self._card("Device Information")
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)
        self.model_value = QLabel("Not Connected")
        self.manufacturer_value = QLabel("Not Connected")
        self.android_value = QLabel("Not Connected")
        self.serial_value = QLabel("Not Connected")
        self.battery_value = QLabel("Not Connected")
        self.storage_value = QLabel("Not Connected")
        fields = [
            ("Model", self.model_value),
            ("Manufacturer", self.manufacturer_value),
            ("Android Version", self.android_value),
            ("Serial Number", self.serial_value),
            ("Battery", self.battery_value),
            ("Storage", self.storage_value),
        ]
        for index, (label_text, value_widget) in enumerate(fields):
            label = QLabel(label_text)
            label.setObjectName("info-label")
            value_widget.setObjectName("info-value")
            value_widget.setWordWrap(True)
            grid.addWidget(label, index // 2 * 2, index % 2)
            grid.addWidget(value_widget, index // 2 * 2 + 1, index % 2)
        card.layout().addLayout(grid)
        return card

    def _create_results_card(self):
        card = self._card("Acquisition Summary")
        rows = [
            ("Files Acquired", self.summary_files_value),
            ("Folders Acquired", self.summary_folders_value),
            ("Total Size", self.summary_size_value),
            ("Hashes Generated", self.summary_hashes_value),
            ("Evidence Files", self.evidence_count_value),
            ("Evidence Size", self.evidence_size_value),
            ("Hash Count", self.hash_count_value),
            ("Category Types", self.category_count_value),
        ]
        for label_text, value_widget in rows:
            value_widget.setObjectName("info-value")
            card.layout().addLayout(self._info_row(label_text, value_widget))
        return card

    def _create_acquisition_panel(self):
        card = self._card("Acquisition Panel")
        layout = card.layout()

        controls = QHBoxLayout()
        self.extract_btn = QPushButton("Acquire Device")
        self.extract_btn.setObjectName("action-btn")
        self.extract_btn.setMinimumHeight(46)
        self.extract_btn.setDisabled(True)
        self.extract_btn.clicked.connect(self.acquire_device)
        self.view_evidence_btn = QPushButton("Open Evidence Explorer")
        self.view_evidence_btn.setEnabled(bool(self.current_case))
        self.view_evidence_btn.clicked.connect(self.open_evidence_viewer)
        controls.addWidget(self.extract_btn)
        controls.addWidget(self.view_evidence_btn)
        controls.addStretch()
        layout.addLayout(controls)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.current_stage_label = QLabel("Waiting for acquisition")
        self.current_stage_label.setObjectName("muted")
        layout.addWidget(self.current_stage_label)

        self.progress_detail_label = QLabel("")
        self.progress_detail_label.setObjectName("muted")
        self.progress_detail_label.setWordWrap(True)
        layout.addWidget(self.progress_detail_label)

        self.coverage_label = QLabel("")
        self.coverage_label.setObjectName("muted")
        self.coverage_label.setWordWrap(True)
        layout.addWidget(self.coverage_label)

        self.resume_banner = QLabel("")
        self.resume_banner.setObjectName("muted")
        self.resume_banner.setWordWrap(True)
        self.resume_banner.setVisible(False)
        layout.addWidget(self.resume_banner)

        self.logs = QTextEdit(self)
        self.logs.setObjectName("log-viewer")
        self.logs.setReadOnly(True)
        self.logs.setMinimumHeight(210)
        self.logs.setPlainText("[INFO] Waiting for device connection...")
        layout.addWidget(self.logs)
        return card

    def _card(self, title_text):
        card = QFrame(self)
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        title = QLabel(title_text)
        title.setObjectName("card-title")
        layout.addWidget(title)
        return card

    def _info_row(self, label_text, value):
        row = QHBoxLayout()
        label = QLabel(label_text)
        label.setObjectName("info-label")
        value_widget = value if isinstance(value, QLabel) else QLabel(str(value))
        value_widget.setObjectName("info-value")
        value_widget.setWordWrap(True)
        row.addWidget(label)
        row.addStretch()
        row.addWidget(value_widget)
        return row

    def _update_extraction_button_state(self):
        self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)

    def _append_log(self, message):
        if not message:
            return
        self.logs.append(message)
        if hasattr(self, "acquisition_hub"):
            self.acquisition_hub.append_log(message)

    def _format_eta(self, seconds):
        if seconds is None:
            return "—"
        seconds = max(0, int(seconds))
        minutes, secs = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours}h {minutes}m"
        if minutes:
            return f"{minutes}m {secs}s"
        return f"{secs}s"

    def _format_speed(self, bytes_per_sec):
        if not bytes_per_sec:
            return "—"
        return f"{self._format_size(bytes_per_sec)}/s"

    @safe_slot
    def _on_acquisition_telemetry(self, telemetry):
        remaining_files = max((telemetry.files_total or 0) - (telemetry.files_done or 0), 0)
        detail_lines = [
            f"Stage: {getattr(telemetry, 'current_stage', '') or getattr(telemetry, 'phase', 'acquisition').replace('_', ' ').title()}",
            f"Current collector: {telemetry.collector or getattr(telemetry, 'current_application', '') or '—'}",
            f"Current artifact: {getattr(telemetry, 'current_artifact', '') or '—'}",
            f"Last completed: {getattr(telemetry, 'last_completed_collector', '') or '—'}",
            f"Elapsed: {getattr(telemetry, 'elapsed_seconds', 0):.0f}s",
            f"Files: {telemetry.files_done} / {telemetry.files_total} ({remaining_files} remaining)",
            f"Bytes copied: {self._format_size(telemetry.bytes_done)}",
            f"Remaining: {self._format_size(max((telemetry.bytes_total or 0) - (telemetry.bytes_done or 0), 0))}",
            f"Speed: {self._format_speed(telemetry.speed_bytes_per_sec)}",
            f"ETA: {self._format_eta(telemetry.eta_seconds)}",
        ]
        if getattr(telemetry, "current_file", ""):
            detail_lines.append(f"Current file: {telemetry.current_file}")
        self.progress_detail_label.setText("\n".join(detail_lines))
        self.progress_bar.setValue(telemetry.percent)

    @safe_slot
    def _on_acquisition_progress(self, value, detail):
        self.progress_bar.setValue(value)
        if detail:
            self.current_stage_label.setText(detail)
            if not detail.startswith("["):
                self._append_log(f"[INFO] {detail}")

    def _normalize_device_id(self, info):
        raw_value = info.get("serial") or info.get("model") or "device"
        normalized = re.sub(r"[^A-Za-z0-9._-]+", "_", raw_value).strip("_")
        return normalized or "device"

    def open_case_dialog(self):
        dialog = CaseDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            case_number = dialog.case_number_input.text().strip()
            if case_number:
                self.current_case = case_number
                if self.sidebar is not None:
                    self.sidebar.set_footer(f"Case: {case_number}")
                self.view_evidence_btn.setEnabled(True)
                self._append_log("[SUCCESS] Case created successfully.")
                self._append_log("[INFO] Ready for acquisition.")
                self._update_extraction_button_state()

    def _effective_device_id(self) -> Optional[str]:
        if not self.current_case:
            return None
        return resolve_device_uid(self.current_case, self.current_device)

    def _restore_saved_device_context(self) -> None:
        """Restore the last known device for this case when ADB is disconnected."""
        if not self.current_case:
            return
        resolved = resolve_device_uid(self.current_case, self.current_device)
        if not resolved:
            return
        self.current_device = resolved
        record = get_device_record(self.current_case, resolved)
        if not record:
            return
        self.current_device_info = {
            "model": record.get("model", ""),
            "manufacturer": record.get("manufacturer", ""),
            "android_version": record.get("android_version", ""),
            "serial": record.get("serial", ""),
            "status": record.get("status", ""),
        }

    def _build_case_path(self):
        return Path(__file__).resolve().parent.parent / "cases" / self.current_case

    def _format_size(self, size_bytes):
        units = ["B", "KB", "MB", "GB", "TB"]
        size = float(size_bytes)
        for unit in units:
            if size < 1024 or unit == units[-1]:
                return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} {unit}"
            size /= 1024
        return f"{size:.1f} TB"

    def _load_existing_acquisition_summary(self) -> None:
        """Populate the acquisition summary card when reopening an existing case."""
        if not self.current_case:
            return
        device_id = self._effective_device_id()
        if not device_id:
            return
        device_root = self._build_case_path() / "devices" / device_id
        summary: Dict[str, Any] = {}
        summary_path = device_root / "acquisition_summary.json"
        if summary_path.exists():
            try:
                payload = json.loads(summary_path.read_text(encoding="utf-8"))
                if isinstance(payload, dict):
                    summary = payload
            except Exception:
                summary = {}

        db_count = 0
        try:
            db_count = self.evidence_manager.repository.count(
                case_number=self.current_case,
                device_uid=device_id,
            )
            if db_count:
                summary.setdefault("evidence_files", db_count)
                summary.setdefault("hash_count", db_count)
        except Exception:
            db_count = 0

        if summary or db_count:
            self._update_results_card(summary)
            self.progress_bar.setValue(0)
            self.current_stage_label.setText("Acquisition complete")
            self.progress_detail_label.setText(
                f"Loaded existing case evidence — {summary.get('evidence_files', db_count)} files indexed."
            )

    def _update_results_card(self, summary):
        self.summary_files_value.setText(str(summary.get("files_acquired", 0)))
        self.summary_folders_value.setText(str(summary.get("folders_acquired", 0)))
        self.summary_size_value.setText(self._format_size(summary.get("total_size", 0)))
        self.summary_hashes_value.setText(str(summary.get("hashes_generated", 0)))

        device_id = self._effective_device_id() or "device_1"
        evidence_dir = self._build_case_path() / "devices" / device_id / "evidence"
        evidence_index_path = self._build_case_path() / "devices" / device_id / "evidence_index.json"
        evidence_count = sum(1 for item in evidence_dir.rglob("*") if item.is_file()) if evidence_dir.exists() else 0

        evidence_items = []
        categories = set()
        if self.current_case:
            query_device = self._effective_device_id()
            if query_device:
                evidence_items = self.evidence_manager.get_evidence_by_device(self.current_case, query_device)

        if evidence_index_path.exists():
            try:
                payload = json.loads(evidence_index_path.read_text(encoding="utf-8"))
                if isinstance(payload, list):
                    evidence_items = payload
                    for entry in payload:
                        category = entry.get("category", "")
                        if category:
                            categories.add(category)
            except Exception:
                pass

        total_evidence_size = sum(int(item.get("size", 0)) for item in evidence_items)
        db_count = 0
        query_device = self._effective_device_id()
        if self.current_case and query_device:
            try:
                db_count = self.evidence_manager.repository.count(
                    case_number=self.current_case,
                    device_uid=query_device,
                )
            except Exception:
                db_count = 0
        evidence_files = summary.get("evidence_files")
        if evidence_files is None:
            evidence_files = db_count or (evidence_count if evidence_count else len(evidence_items))
        hash_count = summary.get("hash_count", db_count or len(evidence_items))
        category_total = summary.get("category_types")
        if category_total is None:
            category_total = len(categories)
        self.evidence_count_value.setText(str(evidence_files))
        size_total = total_evidence_size or int(summary.get("total_size", 0) or 0)
        self.evidence_size_value.setText(self._format_size(size_total))
        self.hash_count_value.setText(str(hash_count))
        self.category_count_value.setText(str(category_total))

    def open_evidence_viewer(self):
        self.sidebar._set_active("evidence")

        def _open() -> None:
            self.navigator.replace_root("evidence_hub", "Evidence Explorer")
            QTimer.singleShot(0, self._refresh_evidence_counts_async)

        self.load_controller.run_deferred("Loading evidence explorer…", _open)

    def open_timeline_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view its timeline.")
            return
        self.sidebar._set_active("evidence")
        self.navigator.replace_root("evidence_hub", "Evidence Explorer")
        self._open_embedded_timeline()

    def open_conversation_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view conversations.")
            return

        from ui.whatsapp_prepare_worker import run_whatsapp_prepare_async

        def _on_prepared(ready: bool, message: str) -> None:
            if not ready:
                return
            self.navigator.replace_root("messages", "Messages")
            self.sidebar._set_active("evidence")
            self._embed_conversation_viewer()
            self.messages_hub.show_conversation("whatsapp")
            self.navigator.push("messages", "WhatsApp", params={"app": "whatsapp"})

        run_whatsapp_prepare_async(
            self,
            case_number=self.current_case,
            device_uid=self.current_device or "",
            on_complete=_on_prepared,
            progress_title="Loading Conversations",
            show_success_dialog=False,
        )

    def open_contacts_viewer(self):
        self.sidebar._set_active("evidence")
        self.navigator.replace_root("evidence_hub", "Evidence Explorer")
        self._open_contacts_hub()

    def open_deleted_recovery_viewer(self):
        self.sidebar._set_active("evidence")
        self.navigator.replace_root("evidence_hub", "Evidence Explorer")
        self._open_embedded_evidence("deleted", None, title="Deleted & Recovered")

    def open_messages_viewer(self):
        self.sidebar._set_active("evidence")
        self.navigator.replace_root("messages", "Messages")

    def open_installed_apps_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view installed applications.")
            return
        self.sidebar._set_active("evidence")
        self.navigator.replace_root("evidence_hub", "Evidence Explorer")
        self._open_applications_hub()

    def open_validation_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view validation reports.")
            return
        self.navigator.replace_root("acquisition", "Acquisition")
        self.acquisition_hub.tabs.setCurrentIndex(4)
        self.sidebar._set_active("acquisition")

    def open_diagnostics_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view acquisition diagnostics.")
            return
        self.navigator.replace_root("acquisition", "Acquisition")
        self.acquisition_hub.tabs.setCurrentIndex(5)
        self.acquisition_hub.refresh_logs()
        self.sidebar._set_active("acquisition")

    def _handle_start_acquisition_from_viewer(self):
        """Bring acquisition forward from the evidence empty state."""
        self.navigator.replace_root("acquisition", "Acquisition")
        if self.sidebar is not None:
            self.sidebar._set_active("acquisition")
        self.show()
        self.raise_()
        self.activateWindow()
        self.acquire_device()

    def acquire_device(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Please open or create a case before acquiring evidence.")
            return

        if not self.device_connected:
            QMessageBox.warning(self, "No Device Connected", "Please connect and authorize a device before acquisition.")
            return

        if self.acquisition_thread is not None and self.acquisition_thread.isRunning():
            QMessageBox.warning(self, "Acquisition In Progress", "An acquisition is already running for this case.")
            return

        log_lifecycle(ACQUISITION_START, f"case={self.current_case}")

        case_path = self._build_case_path()
        case_path.mkdir(parents=True, exist_ok=True)

        device_id = self.current_device or self._normalize_device_id(self.current_device_info or {})
        device_root = case_path / "devices" / device_id
        device_root.mkdir(parents=True, exist_ok=True)

        self._append_log(f"[INFO] Preparing acquisition for device {device_id}")
        self._append_log("[INFO] Acquisition started in background")
        existing_device = get_device_record(self.current_case, device_id)
        if not existing_device:
            create_device_record(self.current_case, device_id, self.current_device_info or {})
            self._append_log("[INFO] Registered new device in the case database")
        else:
            self._append_log("[INFO] Reusing existing device record")

        self.progress_bar.setValue(0)
        self.progress_detail_label.clear()
        self.coverage_label.clear()
        self.extract_btn.setEnabled(False)

        manager = ExtractionManager(
            adb_manager=adb_manager,
            case_path=str(case_path),
            device_id=device_id,
            case_number=self.current_case,
        )

        wizard = AcquisitionWizard(
            manager=manager,
            case_number=self.current_case,
            device_info=self.current_device_info or {},
            parent=self,
        )
        self._active_wizard = wizard
        connect_queued(
            wizard.acquisition_finished,
            lambda result: self._on_wizard_acquisition_finished(result, device_root, device_id, wizard),
        )
        wizard.exec()
        self._active_wizard = None
        if self.extract_btn.isEnabled() is False:
            self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)

    def _finalize_acquisition_wizard(self, wizard: AcquisitionWizard) -> None:
        if wizard is not None:
            wizard.finalize_wizard()

    def _handle_completion_action(self, action: CompletionAction) -> None:
        if action == CompletionAction.OPEN_EVIDENCE_VIEWER:
            self.open_evidence_viewer()
        elif action == CompletionAction.OPEN_REPORTS:
            self.navigator.replace_root("acquisition", "Acquisition")
            self.acquisition_hub.tabs.setCurrentIndex(4)
        elif action == CompletionAction.START_NEW_ACQUISITION:
            QTimer.singleShot(0, self.acquire_device)
        elif action == CompletionAction.EXIT_APPLICATION:
            QApplication.quit()

    def recover_stuck_ui(self) -> None:
        """Close orphan dialogs and re-enable controls without restarting the app."""
        from ui.ui_recovery import recover_application_ui

        if self._telemetry_controller is not None:
            try:
                self._telemetry_controller.stop()
            except Exception:
                pass
            self._telemetry_controller = None
            self._telemetry_queue = None

        if self._active_wizard is not None:
            try:
                self._active_wizard.stop_acquisition_telemetry()
                if hasattr(self._active_wizard, "try_show_completion_from_disk"):
                    self._active_wizard.try_show_completion_from_disk()
                self._active_wizard.reject()
            except Exception:
                pass
            self._active_wizard = None

        self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)
        recover_application_ui(self, reenable_widgets=[self.extract_btn])

    @safe_slot
    def _on_wizard_acquisition_finished(self, result, device_root, device_id, wizard):
        if result.get("status") != "success":
            self._append_log(f"[ERROR] Acquisition ended with error: {result.get('error', 'Acquisition failed')}")
            QMessageBox.critical(self, "Acquisition Failed", f"The acquisition failed: {result.get('error', 'Acquisition failed')}")
            wizard.stop_acquisition_telemetry()
            self._finalize_acquisition_wizard(wizard)
            self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)
            return

        def _wizard_progress(percent: int, detail: str) -> None:
            queue = wizard.telemetry_queue
            if queue is not None:
                queue.push_progress(percent, detail)

        pipeline_result = run_acquisition_completion_pipeline(
            self,
            case_number=self.current_case,
            device_uid=device_id,
            device_root=device_root,
            result=result,
            progress_callback=_wizard_progress,
        )
        wizard.stop_acquisition_telemetry()
        self._append_log("[SUCCESS] Acquisition complete")
        self._append_log(f"[INFO] Evidence records available: {pipeline_result.dialog_data.evidence_count}")

        dialog = AcquisitionCompletionDialog(data=pipeline_result.dialog_data, parent=self)
        dialog.exec()
        action = dialog.chosen_action()
        self._finalize_acquisition_wizard(wizard)
        self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)
        self._handle_completion_action(action)

    def _start_acquisition_legacy(self, manager, device_root):
        self._pending_device_root = device_root
        self._telemetry_queue = AcquisitionTelemetryQueue()
        self._telemetry_controller = AcquisitionTelemetryController(
            self._telemetry_queue,
            progress_bar=self.progress_bar,
            status_label=self.progress_detail_label,
            log_file_path=device_root / "logs" / "acquisition_ui.log",
            parent=self,
        )
        self._telemetry_controller.start()

        self.acquisition_thread = QThread(self)
        self.acquisition_worker = AcquisitionWorker(manager, self._telemetry_queue)
        self.acquisition_worker.moveToThread(self.acquisition_thread)

        connect_queued(self.acquisition_thread.started, self.acquisition_worker.run)
        connect_queued(self.acquisition_worker.finished, self._on_acquisition_finished)
        connect_queued(self.acquisition_worker.failed, self._on_acquisition_failed)
        connect_queued(self.acquisition_worker.finished, self.acquisition_thread.quit)
        connect_queued(self.acquisition_worker.failed, self.acquisition_thread.quit)
        self.acquisition_thread.finished.connect(self._on_acquisition_thread_finished)

        self.acquisition_thread.start()

    def _stop_dashboard_telemetry(self) -> None:
        if self._telemetry_controller is not None:
            self._telemetry_controller.stop()
            self._telemetry_controller = None
        self._telemetry_queue = None

    def _on_acquisition_thread_finished(self):
        """Release the worker/thread once the thread's event loop has exited."""
        if self.acquisition_worker is not None:
            self.acquisition_worker.deleteLater()
            self.acquisition_worker = None
        if self.acquisition_thread is not None:
            self.acquisition_thread.deleteLater()
            self.acquisition_thread = None

    @safe_slot
    def _on_acquisition_finished(self, result):
        self._stop_dashboard_telemetry()
        device_root = self._pending_device_root
        device_id = self.current_device or "device_1"
        if result.get("status") != "success":
            self._append_log(f"[ERROR] Acquisition ended with error: {result.get('error', 'Acquisition failed')}")
            QMessageBox.critical(self, "Acquisition Failed", f"The acquisition failed: {result.get('error', 'Acquisition failed')}")
            self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)
            return

        pipeline_result = run_acquisition_completion_pipeline(
            self,
            case_number=self.current_case,
            device_uid=device_id,
            device_root=device_root,
            result=result,
        )
        self._append_log("[SUCCESS] Acquisition complete")
        self._append_log(f"[INFO] Total Evidence Files: {pipeline_result.dialog_data.evidence_count}")
        self._append_log(f"[INFO] Total Evidence Size: {self.evidence_size_value.text()}")
        self._append_log(f"[INFO] Total Hashes: {self.hash_count_value.text()}")

        metadata_path = device_root / "metadata.json"
        manifest_path = device_root / "hashes" / "manifest.json"
        log_path = device_root / "logs" / "acquisition.log"

        self._append_log(f"[INFO] Verified metadata.json: {'YES' if metadata_path.exists() else 'NO'}")
        self._append_log(f"[INFO] Verified manifest.json: {'YES' if manifest_path.exists() else 'NO'}")
        self._append_log(f"[INFO] Verified acquisition.log: {'YES' if log_path.exists() else 'NO'}")

        dialog = AcquisitionCompletionDialog(data=pipeline_result.dialog_data, parent=self)
        dialog.exec()
        action = dialog.chosen_action()
        self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)
        self._handle_completion_action(action)

    def _update_coverage_display(self, coverage_report):
        if not coverage_report:
            self.coverage_label.clear()
            return
        lines = ["Coverage:"]
        messaging = coverage_report.get("messaging") or {}
        for app_name, status in messaging.items():
            if not isinstance(status, dict):
                continue
            media = "✓" if status.get("media") else "✗"
            database = "✓" if status.get("database") else "✗"
            line = f"{app_name.title()}: Media {media}  Database {database}"
            if status.get("reason"):
                line += f"  ({status['reason']})"
            lines.append(line)
        artifacts = coverage_report.get("artifacts") or {}
        for key in ("browser_history", "wifi", "downloads"):
            item = artifacts.get(key) or {}
            if isinstance(item, dict):
                mark = "YES" if item.get("acquired") else "NO"
                reason = f" — {item['reason']}" if item.get("reason") else ""
                lines.append(f"{key.replace('_', ' ').title()}: {mark}{reason}")
        self.coverage_label.setText("\n".join(lines))

    def _on_acquisition_failed(self, message):
        self._stop_dashboard_telemetry()
        self._append_log(f"[ERROR] Acquisition failed: {message}")
        QMessageBox.critical(self, "Acquisition Failed", f"The acquisition failed: {message}")
        self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)

    def _set_disconnected_device_ui(self):
        for row in [
            self.usb_status,
            self.adb_status,
            self.debug_status,
            self.unlock_status,
            self.airplane_status,
        ]:
            row.set_status("error", "Failed")

        empty_info = {
            "model": "Not Connected",
            "manufacturer": "Not Connected",
            "android_version": "Not Connected",
            "serial": "Not Connected",
            "battery": "Not Connected",
            "storage": "Not Connected",
        }
        self._update_device_labels(empty_info)

    def _update_device_labels(self, info):
        self.model_value.setText(info.get("model", "Not Connected"))
        self.manufacturer_value.setText(info.get("manufacturer", "Not Connected"))
        self.android_value.setText(info.get("android_version", "Not Connected"))
        self.serial_value.setText(info.get("serial", "Not Connected"))
        self.battery_value.setText(info.get("battery", "Not Connected"))
        self.storage_value.setText(info.get("storage", "Not Connected"))
        self.device_hub.device_panel.update_device_info(info)

    @safe_slot
    def refresh_device_status(self):
        try:
            self.check_device()
        except Exception as exc:
            self._append_log(f"[WARNING] Device status refresh failed: {exc}")

    def check_device(self):
        connected = is_device_connected()
        info = get_device_info()

        if not connected:
            self._set_disconnected_device_ui()
            self.device_connected = False
            self._append_log("[ERROR] No authorized device detected.")
            self._update_extraction_button_state()
            QApplication.processEvents()
            return

        self.usb_status.set_status("ok", "Connected")
        self.adb_status.set_status("ok", "Authorized")

        debug_state = get_usb_debugging_status()
        if debug_state == "ENABLED":
            self.debug_status.set_status("ok", "Enabled")
        elif debug_state == "DISABLED":
            self.debug_status.set_status("warning", "Disabled")
        else:
            self.debug_status.set_status("warning", "Unknown")

        lock_state = get_screen_lock_status()
        if lock_state == "UNLOCKED":
            self.unlock_status.set_status("ok", "Unlocked")
        elif lock_state == "LOCKED":
            self.unlock_status.set_status("warning", "Locked")
        else:
            self.unlock_status.set_status("warning", "Unknown")

        airplane_state = get_airplane_mode_status()
        if airplane_state == "ON":
            self.airplane_status.set_status("ok", "ON")
            self._append_log("[INFO] Airplane Mode is enabled.")
        elif airplane_state == "OFF":
            self.airplane_status.set_status("error", "Forensic Warning: Airplane Mode is disabled. Incoming data may modify evidence.")
            self._append_log("[WARNING] Airplane Mode is OFF. Incoming calls, messages, cloud sync, or remote activity may modify evidence.")
        else:
            self.airplane_status.set_status("warning", "Unknown")
            self._append_log("[WARNING] Could not determine Airplane Mode status.")

        self.current_device_info = info
        self.current_device = self._normalize_device_id(info)
        self._update_device_labels(info)

        self.device_connected = True
        self._append_log(f"[SUCCESS] Device detected: {self.current_device}")
        self._update_extraction_button_state()
        QApplication.processEvents()


def main():
    app = QApplication(sys.argv)
    theme_path = Path(__file__).resolve().parent.parent / "assets" / "styles" / "theme.qss"
    if theme_path.exists():
        app.setStyleSheet(theme_path.read_text(encoding="utf-8"))
    window = DashboardWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()