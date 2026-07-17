"""Intelligent Acquisition Manager wizard (Phase 7.7)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtCore import QThread, QObject, Signal, QTimer, Qt, QSize
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.acquisition.estimate import estimate_acquisition
from core.acquisition.investigation_types import DEFAULT_INVESTIGATION_TYPE, list_investigation_types
from core.connector.permissions import format_connector_permission_status
from core.extraction_manager import ExtractionManager
from database.case_manager import load_case
from core.ui.acquisition_telemetry_queue import AcquisitionTelemetryQueue
from core.debug.crash_handler import wrap_qthread_worker_run
from ui.acquisition_completion_watch import AcquisitionCompletionWatchThread, _load_completion_result
from ui.acquisition_telemetry_controller import AcquisitionTelemetryController
from ui.connector_prompts import build_acquisition_success_message
from ui.connector_uninstall_worker import ConnectorUninstallWorker
from ui.qt_helpers import connect_queued
from ui.acquisition_lifecycle import ACQUISITION_COMPLETE, log_lifecycle


class DeviceProbeWorker(QObject):
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, manager: ExtractionManager):
        super().__init__()
        self.manager = manager

    def run(self) -> None:
        try:
            self.finished.emit(self.manager.probe_device())
        except Exception as exc:
            self.failed.emit(str(exc))


class ConnectorInstallWorker(QObject):
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, manager: ExtractionManager, choice: str):
        super().__init__()
        self.manager = manager
        self.choice = choice

    def run(self) -> None:
        try:
            if self.choice == "install":
                self.finished.emit(self.manager.prepare_connector("install"))
            else:
                self.finished.emit(self.manager.prepare_connector("skip"))
        except Exception as exc:
            self.failed.emit(str(exc))


class CapabilityScanWorker(QObject):
    finished = Signal(dict)
    progress = Signal(str)
    failed = Signal(str)

    def __init__(self, manager: ExtractionManager, investigation_type: str):
        super().__init__()
        self.manager = manager
        self.investigation_type = investigation_type

    def run(self) -> None:
        try:
            def _on_progress(snapshot: Dict[str, Any]) -> None:
                message = snapshot.get("message") or snapshot.get("phase") or "Scanning device capabilities..."
                self.progress.emit(str(message))

            self.progress.emit("Scanning device capabilities...")
            report = self.manager.scan_capabilities(
                investigation_type=self.investigation_type,
                progress_callback=_on_progress,
            )
            self.finished.emit(report)
        except Exception as exc:
            self.failed.emit(str(exc))


class IntelligentAcquisitionThread(QThread):
    """Run acquisition on a dedicated thread (``QThread.run``), not the UI thread."""

    finished_ok = Signal(dict)
    failed = Signal(str)

    def __init__(
        self,
        manager: ExtractionManager,
        investigation_type: str,
        capability_report: Dict[str, Any],
        telemetry_queue: AcquisitionTelemetryQueue,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self.manager = manager
        self.investigation_type = investigation_type
        self.capability_report = capability_report
        self.telemetry_queue = telemetry_queue

    def run(self) -> None:
        try:
            queue = self.telemetry_queue
            self.manager.set_progress_callback(lambda v, d: queue.push_progress(v, d))
            self.manager.set_telemetry_callback(queue.push_telemetry)
            self.manager.set_log_callback(queue.push_log)
            result = self.manager.run_intelligent_acquisition(
                investigation_type=self.investigation_type,
                capability_report=self.capability_report,
            )
            queue.set_active(False)
            queue.push_progress(100, "Acquisition complete")
            queue.push_log("[SUCCESS] Extraction complete")
            self.finished_ok.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class AcquisitionWizard(QDialog):
    """Multi-step wizard: case → device → capability scan → investigation → review → acquire."""

    acquisition_finished = Signal(dict)

    def __init__(
        self,
        manager: ExtractionManager,
        case_number: str,
        device_info: Optional[Dict[str, Any]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self.manager = manager
        self.case_number = case_number
        self.device_info = device_info or {}
        self.capability_report: Dict[str, Any] = {}
        self.device_details: Dict[str, Any] = {}
        self.estimate: Dict[str, Any] = {}
        self.connector_choice: Optional[str] = None
        self._scan_thread: Optional[QThread] = None
        self._scan_worker: Optional[CapabilityScanWorker] = None
        self._probe_thread: Optional[QThread] = None
        self._probe_worker: Optional[DeviceProbeWorker] = None
        self._connector_thread: Optional[QThread] = None
        self._connector_worker: Optional[ConnectorInstallWorker] = None
        self._acq_thread: Optional[IntelligentAcquisitionThread] = None
        self._telemetry_queue: Optional[AcquisitionTelemetryQueue] = None
        self._telemetry_controller: Optional[AcquisitionTelemetryController] = None
        self._completion_watch: Optional[AcquisitionCompletionWatchThread] = None
        self._connector_uninstall_thread: Optional[QThread] = None
        self._acquisition_completed = False
        self._pending_result: Optional[Dict[str, Any]] = None
        self._completion_ui_timer = QTimer(self)
        self._completion_ui_timer.setInterval(3000)
        self._completion_ui_timer.timeout.connect(self._poll_completion_ui)

        self.setWindowTitle("Intelligent Acquisition Manager")
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowSystemMenuHint
        )
        self.setSizeGripEnabled(False)
        self._build_ui()
        self._apply_window_constraints()
        self._load_case_page()

    def sizeHint(self) -> QSize:
        return QSize(600, 460)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_window_constraints()
        if self.stack.currentIndex() == 7 and not self._acquisition_completed:
            QTimer.singleShot(800, self.try_show_completion_from_disk)

    def reject(self) -> None:
        try:
            self._stop_background_work()
        except RuntimeError:
            self._clear_stale_thread_refs()
        super().reject()

    def closeEvent(self, event) -> None:
        try:
            self._stop_background_work()
        except RuntimeError:
            self._clear_stale_thread_refs()
        super().closeEvent(event)

    def _clear_stale_thread_refs(self) -> None:
        self._acq_thread = None
        self._scan_thread = None
        self._probe_thread = None
        self._connector_thread = None
        self._connector_uninstall_thread = None

    @staticmethod
    def _thread_is_running(thread: Optional[QThread]) -> bool:
        if thread is None:
            return False
        try:
            return thread.isRunning()
        except RuntimeError:
            return False

    def _stop_background_work(self) -> None:
        self._stop_telemetry_controller()
        self._stop_completion_watch()
        self._completion_ui_timer.stop()
        for attr in (
            "_scan_thread",
            "_probe_thread",
            "_connector_thread",
            "_acq_thread",
            "_connector_uninstall_thread",
        ):
            thread = getattr(self, attr, None)
            if not self._thread_is_running(thread):
                setattr(self, attr, None)
                continue
            thread.quit()
            thread.wait(2000)
            setattr(self, attr, None)

    def _apply_window_constraints(self) -> None:
        """Keep the wizard compact and always within the visible screen."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(600, 460)
            return

        available = screen.availableGeometry()
        max_w = max(480, int(available.width() * 0.88))
        max_h = max(360, int(available.height() * 0.88))
        self.setMaximumSize(max_w, max_h)

        width = min(600, max_w)
        height = min(460, max_h)
        self.setMinimumSize(min(480, max_w), min(360, max_h))
        self.resize(width, height)

        if self.parentWidget() is not None:
            center = self.parentWidget().frameGeometry().center()
        else:
            center = available.center()
        x = center.x() - width // 2
        y = center.y() - height // 2
        x = max(available.x(), min(x, available.right() - width + 1))
        y = max(available.y(), min(y, available.bottom() - height + 1))
        self.move(x, y)

    def _wrap_in_scroll_area(self, inner: QWidget) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inner)
        layout.addWidget(scroll)
        return page

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        self.step_label = QLabel("Step 1 of 8 — Case Details")
        self.step_label.setObjectName("section-title")
        layout.addWidget(self.step_label)

        self.stack = QStackedWidget(self)
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.stack.addWidget(self._build_case_page())
        self.stack.addWidget(self._build_device_page())
        self.stack.addWidget(self._build_connector_page())
        self.stack.addWidget(self._build_investigation_page())
        self.stack.addWidget(self._build_scan_page())
        self.stack.addWidget(self._build_apps_page())
        self.stack.addWidget(self._build_review_page())
        self.stack.addWidget(self._build_progress_page())
        layout.addWidget(self.stack, stretch=1)

        nav = QHBoxLayout()
        self.back_btn = QPushButton("Back")
        self.back_btn.clicked.connect(self._go_back)
        self.next_btn = QPushButton("Next")
        self.next_btn.setObjectName("primary-btn")
        self.next_btn.clicked.connect(self._go_next)
        self.cancel_btn = QPushButton("Close")
        self.cancel_btn.clicked.connect(self.reject)
        self.finish_btn = QPushButton("Finish")
        self.finish_btn.setObjectName("primary-btn")
        self.finish_btn.clicked.connect(self._on_finish_clicked)
        self.finish_btn.hide()
        nav.addWidget(self.back_btn)
        nav.addStretch()
        nav.addWidget(self.cancel_btn)
        nav.addWidget(self.finish_btn)
        nav.addWidget(self.next_btn)
        layout.addLayout(nav)

    def _card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card.setLayout(QVBoxLayout())
        return card

    def _build_case_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        card = self._card()
        self.case_summary = QLabel()
        self.case_summary.setWordWrap(True)
        card.layout().addWidget(self.case_summary)
        layout.addWidget(card)
        layout.addStretch()
        return self._wrap_in_scroll_area(inner)

    def _build_device_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        card = self._card()
        grid = QGridLayout()
        self.device_fields: Dict[str, QLabel] = {}
        for row, key in enumerate(
            [
                "manufacturer",
                "model",
                "android_version",
                "api_level",
                "encryption",
                "storage",
                "battery",
                "root_status",
                "usb_debugging",
                "screen_lock",
            ]
        ):
            label = QLabel(key.replace("_", " ").title())
            value = QLabel("—")
            value.setWordWrap(True)
            self.device_fields[key] = value
            grid.addWidget(label, row, 0)
            grid.addWidget(value, row, 1)
        card.layout().addLayout(grid)
        layout.addWidget(card)
        layout.addStretch()
        return self._wrap_in_scroll_area(inner)

    def _build_connector_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        card = self._card()
        self.connector_message = QLabel()
        self.connector_message.setWordWrap(True)
        self.connector_status = QLabel("")
        self.connector_status.setObjectName("muted")
        self.connector_status.setWordWrap(True)
        self.connector_status.setMaximumHeight(120)
        card.layout().addWidget(self.connector_message)
        card.layout().addWidget(self.connector_status)

        actions = QHBoxLayout()
        self.connector_install_btn = QPushButton("Install")
        self.connector_install_btn.setObjectName("primary-btn")
        self.connector_install_btn.clicked.connect(self._on_connector_install)
        self.connector_skip_btn = QPushButton("Skip")
        self.connector_skip_btn.clicked.connect(self._on_connector_skip)
        self.connector_browse_btn = QPushButton("Browse APK...")
        self.connector_browse_btn.clicked.connect(self._on_connector_browse_apk)
        self.connector_retry_btn = QPushButton("Retry")
        self.connector_retry_btn.clicked.connect(self._on_connector_retry)
        self.connector_retry_btn.hide()
        self.connector_open_btn = QPushButton("Open on Phone")
        self.connector_open_btn.clicked.connect(self._on_connector_open_on_phone)
        self.connector_permissions_btn = QPushButton("Grant Permissions on Phone")
        self.connector_permissions_btn.clicked.connect(self._on_connector_grant_permissions)
        self.connector_cancel_btn = QPushButton("Close")
        self.connector_cancel_btn.clicked.connect(self.reject)
        self.connector_cancel_btn.hide()
        actions.addWidget(self.connector_install_btn)
        actions.addWidget(self.connector_browse_btn)
        actions.addWidget(self.connector_skip_btn)
        actions.addWidget(self.connector_open_btn)
        actions.addWidget(self.connector_permissions_btn)
        actions.addWidget(self.connector_retry_btn)
        actions.addWidget(self.connector_cancel_btn)
        actions.addStretch()
        card.layout().addLayout(actions)
        layout.addWidget(card)
        layout.addStretch()
        return self._wrap_in_scroll_area(inner)

    def _load_connector_page(self) -> None:
        self._hide_connector_timeout_actions()
        apk_status = self.manager.check_connector_apk()

        if self.manager.connector_is_installed():
            self.connector_message.setText(
                "The MFT-Pro Forensic Connector is already installed on this device.\n\n"
                "Open it on the phone and tap Grant Permissions before acquisition collects "
                "contacts, SMS, call logs, and media."
            )
            self.connector_choice = "installed"
            self.connector_install_btn.setEnabled(False)
            self.connector_skip_btn.setEnabled(False)
            self.connector_open_btn.setEnabled(True)
            self.connector_permissions_btn.setEnabled(True)
            self.next_btn.setEnabled(True)
            self._refresh_connector_permission_status()
            return

        if not apk_status.get("available"):
            self.connector_message.setText(
                "The connector APK file was not found in this installation.\n\n"
                f"{apk_status.get('message', '')}\n\n"
                "Click Browse APK to select a built connector APK, or Skip to continue without it."
            )
            self.connector_status.setText("Status: APK not found — browse or skip")
            self.connector_choice = None
            self.connector_install_btn.setEnabled(False)
            self.connector_browse_btn.setEnabled(True)
            self.connector_skip_btn.setEnabled(True)
            self.next_btn.setEnabled(False)
            return

        self.connector_message.setText(
            "The MFT-Pro Forensic Connector can collect additional Android artifacts "
            "that are not available through standard ADB acquisition.\n\n"
            "After install, the connector opens on your phone — tap Grant Permissions "
            "and allow each prompt (Contacts, SMS, Call logs, Photos, etc.).\n\n"
            "Do you want to install the temporary MFT-Pro Connector on this device?"
        )
        self.connector_status.setText(f"Status: APK ready — {apk_status.get('path', '')}")
        self.connector_choice = None
        self.connector_install_btn.setEnabled(True)
        self.connector_browse_btn.setEnabled(True)
        self.connector_skip_btn.setEnabled(True)
        self.connector_open_btn.setEnabled(False)
        self.connector_permissions_btn.setEnabled(False)
        self.next_btn.setEnabled(False)

    def _on_connector_open_on_phone(self) -> None:
        result = self.manager.launch_connector_app()
        if result.get("status") == "error":
            self.connector_status.setText(f"Could not open connector on phone: {result.get('error', 'unknown')}")
        else:
            self.connector_status.setText(
                "Connector opened on phone. Tap Grant Permissions and allow each prompt."
            )

    def _on_connector_grant_permissions(self) -> None:
        if not self.manager.connector_is_installed():
            self.connector_status.setText("Connector is not installed on the device.")
            return
        result = self.manager.launch_connector_app()
        if result.get("status") != "success":
            self.connector_status.setText(
                f"Could not open connector on phone: {result.get('error', 'unknown')}"
            )
            return
        self._refresh_connector_permission_status()

    def _refresh_connector_permission_status(self) -> None:
        if not self.manager.connector_is_installed():
            self.connector_status.setText("Connector is not installed on the device.")
            return
        permission_result = self.manager.check_connector_permissions()
        status_line = format_connector_permission_status(permission_result)
        if permission_result.get("all_granted"):
            self.connector_status.setText(status_line)
        else:
            self.connector_status.setText(
                f"{status_line}\nUse Open on Phone if no permission prompts appear."
            )

    def _on_connector_browse_apk(self) -> None:
        from core.connector.apk_resolver import save_connector_apk_path, set_session_connector_apk_path

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select MFT-Pro Connector APK",
            "",
            "Android APK (*.apk)",
        )
        if not path:
            return
        set_session_connector_apk_path(path)
        save_connector_apk_path(path)
        self._load_connector_page()

    def _hide_connector_timeout_actions(self) -> None:
        self.connector_retry_btn.hide()
        self.connector_cancel_btn.hide()
        self.connector_install_btn.show()
        self.connector_browse_btn.show()
        self.connector_skip_btn.show()
        self.connector_open_btn.show()
        self.connector_permissions_btn.show()

    def _show_connector_timeout_actions(self) -> None:
        self.connector_install_btn.hide()
        self.connector_install_btn.setEnabled(False)
        self.connector_skip_btn.show()
        self.connector_skip_btn.setEnabled(True)
        self.connector_retry_btn.show()
        self.connector_cancel_btn.show()
        self.connector_retry_btn.setEnabled(True)
        self.connector_cancel_btn.setEnabled(True)

    def _on_connector_install(self) -> None:
        self._hide_connector_timeout_actions()
        self.connector_install_btn.setEnabled(False)
        self.connector_skip_btn.setEnabled(False)
        self.connector_status.setText("Installing connector and waiting for handshake (max 30s)...")
        self._start_connector_worker("install")

    def _on_connector_skip(self) -> None:
        """Skip is synchronous — completes in under one second."""
        self._hide_connector_timeout_actions()
        self.connector_install_btn.setEnabled(False)
        self.connector_skip_btn.setEnabled(False)
        try:
            self.manager.prepare_connector("skip")
            self.connector_status.setText("Skipped — acquisition will continue without the connector.")
            self.connector_choice = "skip"
        except Exception as exc:
            self.connector_status.setText(f"Skip failed: {exc}. Continuing without connector.")
            self.connector_choice = "skip"
        self.next_btn.setEnabled(True)

    def _on_connector_retry(self) -> None:
        self.connector_choice = None
        self.next_btn.setEnabled(False)
        self._on_connector_install()

    def _start_connector_worker(self, choice: str) -> None:
        self._connector_thread = QThread(self)
        self._connector_worker = ConnectorInstallWorker(self.manager, choice)
        wrap_qthread_worker_run(self._connector_worker)
        self._connector_worker.moveToThread(self._connector_thread)
        connect_queued(self._connector_thread.started, self._connector_worker.run)
        connect_queued(self._connector_worker.finished, lambda result: self._on_connector_finished(choice, result))
        connect_queued(self._connector_worker.failed, self._on_connector_failed)
        connect_queued(self._connector_worker.finished, self._connector_thread.quit)
        connect_queued(self._connector_worker.failed, self._connector_thread.quit)
        self._connector_thread.start()

    def _on_connector_finished(self, choice: str, result: Dict[str, Any]) -> None:
        if choice == "install":
            status = result.get("status", "error")
            timings = result.get("timings") or {}
            timing_note = ""
            if timings:
                parts = []
                if timings.get("install_seconds") is not None:
                    parts.append(f"install {timings['install_seconds']}s")
                if timings.get("handshake_seconds") is not None:
                    parts.append(f"handshake {timings['handshake_seconds']}s")
                if parts:
                    timing_note = f" ({', '.join(parts)})"

            if status == "timeout":
                self.connector_status.setText(
                    f"Connector handshake timed out after 30 seconds{timing_note}. "
                    "Retry installation, skip the connector, or cancel the wizard."
                )
                self.connector_choice = None
                self._show_connector_timeout_actions()
                self.next_btn.setEnabled(False)
                return

            if status in {"success", "already_installed"}:
                version = result.get("version", "")
                launch_seconds = (result.get("timings") or {}).get("launch_seconds")
                timing_note = f" (launch {launch_seconds}s)" if launch_seconds is not None else ""
                base_status = (
                    f"Installed successfully{f' (v{version})' if version else ''}{timing_note}."
                )
                self.connector_choice = "install"
                self.connector_open_btn.setEnabled(True)
                self.connector_permissions_btn.setEnabled(True)
                self.manager.launch_connector_app()
                permission_result = self.manager.check_connector_permissions()
                permission_line = format_connector_permission_status(permission_result)
                self.connector_status.setText(
                    f"{base_status}\n{permission_line}\n"
                    "On the phone: tap Grant Permissions and allow each prompt."
                )
            else:
                error = result.get("error", "Installation failed")
                self.connector_status.setText(f"Install failed: {error}. You may skip to continue.")
                self.connector_choice = None
                self.connector_install_btn.setEnabled(False)
                self.connector_skip_btn.setEnabled(True)
                self.next_btn.setEnabled(False)
                return
        else:
            self.connector_status.setText("Skipped — acquisition will continue without the connector.")
            self.connector_choice = "skip"

        self.connector_install_btn.setEnabled(False)
        self.connector_skip_btn.setEnabled(False)
        self.next_btn.setEnabled(True)

    def _on_connector_failed(self, message: str) -> None:
        self.connector_status.setText(f"Connector step failed: {message}. Continuing without connector.")
        self.connector_choice = "skip"
        self.next_btn.setEnabled(True)

    def _build_scan_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        card = self._card()
        self.scan_status = QLabel("Click Next to begin capability scan.")
        self.scan_status.setWordWrap(True)
        self.scan_progress = QProgressBar()
        self.scan_progress.setRange(0, 0)
        card.layout().addWidget(self.scan_status)
        card.layout().addWidget(self.scan_progress)
        layout.addWidget(card)
        layout.addStretch()
        return self._wrap_in_scroll_area(inner)

    def _build_investigation_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        card = self._card()
        card.layout().addWidget(QLabel("Select investigation type:"))
        self.investigation_combo = QComboBox()
        for item in list_investigation_types():
            self.investigation_combo.addItem(item.label, item.key)
            if item.is_default:
                self.investigation_combo.setCurrentIndex(self.investigation_combo.count() - 1)
        card.layout().addWidget(self.investigation_combo)
        layout.addWidget(card)
        layout.addStretch()
        return self._wrap_in_scroll_area(inner)

    def _build_apps_page(self) -> QWidget:
        inner = QWidget()
        self.apps_layout = QVBoxLayout(inner)
        return self._wrap_in_scroll_area(inner)

    def _build_review_page(self) -> QWidget:
        inner = QWidget()
        layout = QVBoxLayout(inner)
        card = self._card()
        self.review_label = QLabel()
        self.review_label.setWordWrap(True)
        card.layout().addWidget(self.review_label)
        layout.addWidget(card)
        layout.addStretch()
        return self._wrap_in_scroll_area(inner)

    def _build_progress_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        card = self._card()
        self.acquire_progress = QProgressBar()
        self.acquire_status = QLabel("Waiting to start acquisition...")
        self.acquire_status.setWordWrap(True)
        self.acquire_status.setMaximumHeight(72)

        self.acquire_success_panel = QFrame()
        self.acquire_success_panel.setObjectName("card")
        success_layout = QVBoxLayout(self.acquire_success_panel)
        self.acquire_success_title = QLabel("Acquisition complete")
        self.acquire_success_title.setObjectName("section-title")
        self.acquire_success_body = QLabel("")
        self.acquire_success_body.setWordWrap(True)
        success_layout.addWidget(self.acquire_success_title)
        success_layout.addWidget(self.acquire_success_body)
        self.acquire_success_panel.hide()

        self.connector_post_panel = QFrame()
        self.connector_post_panel.setObjectName("card")
        connector_layout = QVBoxLayout(self.connector_post_panel)
        self.connector_post_message = QLabel(
            "The MFT-Pro Forensic Connector was installed temporarily for this acquisition.\n"
            "Remove it from the device when you are done reviewing the results."
        )
        self.connector_post_message.setWordWrap(True)
        self.connector_post_status = QLabel("")
        self.connector_post_status.setObjectName("muted")
        self.connector_post_status.setWordWrap(True)
        connector_actions = QHBoxLayout()
        self.connector_uninstall_btn = QPushButton("Uninstall Connector")
        self.connector_uninstall_btn.setObjectName("primary-btn")
        self.connector_uninstall_btn.clicked.connect(lambda: self._on_connector_uninstall_choice("uninstall"))
        self.connector_keep_btn = QPushButton("Keep Installed")
        self.connector_keep_btn.clicked.connect(lambda: self._on_connector_uninstall_choice("keep"))
        connector_actions.addWidget(self.connector_uninstall_btn)
        connector_actions.addWidget(self.connector_keep_btn)
        connector_actions.addStretch()
        connector_layout.addWidget(self.connector_post_message)
        connector_layout.addWidget(self.connector_post_status)
        connector_layout.addLayout(connector_actions)
        self.connector_post_panel.hide()

        self.acquire_detail = QTextEdit()
        self.acquire_detail.setReadOnly(True)
        self.acquire_detail.setMinimumHeight(90)
        self.acquire_detail.setMaximumHeight(140)
        card.layout().addWidget(self.acquire_status)
        card.layout().addWidget(self.acquire_progress)
        card.layout().addWidget(self.acquire_success_panel)
        card.layout().addWidget(self.connector_post_panel)
        card.layout().addWidget(self.acquire_detail)
        layout.addWidget(card)
        return page

    def _load_case_page(self) -> None:
        case = load_case(self.case_number) or {}
        lines = [
            f"Case Number: {self.case_number}",
            f"Case Name: {case.get('case_name', '—')}",
            f"Examiner: {case.get('examiner_name', '—')}",
            f"Organization: {case.get('organization', '—')}",
        ]
        self.case_summary.setText("\n".join(lines))

    def _load_device_page(self) -> None:
        for widget in self.device_fields.values():
            widget.setText("Loading...")
        self._probe_thread = QThread(self)
        self._probe_worker = DeviceProbeWorker(self.manager)
        wrap_qthread_worker_run(self._probe_worker)
        self._probe_worker.moveToThread(self._probe_thread)
        connect_queued(self._probe_thread.started, self._probe_worker.run)
        connect_queued(self._probe_worker.finished, self._on_device_probe_finished)
        connect_queued(self._probe_worker.failed, self._on_device_probe_failed)
        connect_queued(self._probe_worker.finished, self._probe_thread.quit)
        connect_queued(self._probe_worker.failed, self._probe_thread.quit)
        self._probe_thread.start()

    def _on_device_probe_finished(self, details: Dict[str, Any]) -> None:
        self.device_details = details
        merged = {**self.device_info, **self.device_details}
        for key, widget in self.device_fields.items():
            widget.setText(str(merged.get(key, "—")))

    def _on_device_probe_failed(self, message: str) -> None:
        for widget in self.device_fields.values():
            widget.setText("Unavailable")
        self.device_details = {"error": message}

    def _start_capability_scan(self) -> None:
        investigation_type = self.investigation_combo.currentData() or DEFAULT_INVESTIGATION_TYPE
        self.scan_status.setText("Running capability scan (no files copied)...")
        self.scan_progress.setRange(0, 0)
        self._scan_thread = QThread(self)
        self._scan_worker = CapabilityScanWorker(self.manager, investigation_type)
        wrap_qthread_worker_run(self._scan_worker)
        self._scan_worker.moveToThread(self._scan_thread)
        connect_queued(self._scan_thread.started, self._scan_worker.run)
        connect_queued(self._scan_worker.finished, self._on_scan_finished)
        connect_queued(self._scan_worker.failed, self._on_scan_failed)
        connect_queued(self._scan_worker.progress, self._on_scan_progress)
        connect_queued(self._scan_worker.finished, self._scan_thread.quit)
        connect_queued(self._scan_worker.failed, self._scan_thread.quit)
        self._scan_thread.start()

    def _on_scan_progress(self, message: str) -> None:
        self.scan_status.setText(message)

    def _on_scan_finished(self, report: Dict[str, Any]) -> None:
        self.capability_report = report
        self.scan_progress.setRange(0, 100)
        self.scan_progress.setValue(100)
        self.scan_status.setText("Capability scan complete.")
        self._populate_apps_page()
        self.estimate = estimate_acquisition(report)
        self._populate_review()
        if self.stack.currentIndex() == 4:
            self.stack.setCurrentIndex(5)
            self._update_step_label()

    def _on_scan_failed(self, message: str) -> None:
        self.scan_progress.setRange(0, 100)
        self.scan_status.setText(f"Scan failed: {message}")

    def _populate_apps_page(self) -> None:
        while self.apps_layout.count():
            item = self.apps_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        report = self.capability_report or {}
        profile = report.get("android_profile") or {}
        device = report.get("device_details") or {}

        summary_lines = [
            "<b>Device</b>",
            f"Android Version: {profile.get('android_version') or device.get('android_version', '—')}",
            f"Manufacturer: {profile.get('manufacturer') or device.get('manufacturer', '—')}",
            f"Model: {profile.get('model') or device.get('model', '—')}",
            f"Storage Root: {report.get('storage_root', '—')}",
            f"Storage Roots: {', '.join(report.get('storage_roots') or []) or '—'}",
            f"Acquisition Coverage: {report.get('acquisition_coverage_percent', 0)}%",
        ]
        self.apps_layout.addWidget(QLabel("<br/>".join(summary_lines)))

        warnings = report.get("warnings") or []
        if warnings:
            self.apps_layout.addWidget(QLabel("<b>Warnings</b>"))
            for warning in warnings:
                self.apps_layout.addWidget(QLabel(f"  ⚠ {warning}"))

        recommendations = report.get("recommendations") or []
        if recommendations:
            self.apps_layout.addWidget(QLabel("<b>Recommendations</b>"))
            for note in recommendations:
                self.apps_layout.addWidget(QLabel(f"  • {note}"))

        self.apps_layout.addWidget(QLabel("<b>Installed Messaging Apps</b>"))
        messaging = report.get("messaging") or {}
        for app_key, app_data in messaging.items():
            packages = app_data.get("packages") or {}
            primary = packages.get(app_key) or next(iter(packages.values()), {})
            title = QLabel(f"<b>{primary.get('display_name', app_key.title())}</b>")
            self.apps_layout.addWidget(title)
            if not primary.get("installed"):
                self.apps_layout.addWidget(QLabel("  Installed: No"))
                continue

            caps = ", ".join(primary.get("capabilities") or []) or "—"
            restrictions = ", ".join(primary.get("restrictions") or []) or "—"
            parser_ready = "Yes" if primary.get("parser_ready") else "No"
            self.apps_layout.addWidget(QLabel(f"  Installed: Yes"))
            self.apps_layout.addWidget(QLabel(f"  Package: {primary.get('package', '—')}"))
            self.apps_layout.addWidget(QLabel(f"  Version: {primary.get('version', '—')}"))
            self.apps_layout.addWidget(QLabel(f"  Capabilities: {caps}"))
            self.apps_layout.addWidget(QLabel(f"  Restrictions: {restrictions}"))
            self.apps_layout.addWidget(QLabel(f"  Parser Ready: {parser_ready}"))
            reason = primary.get("parser_ready_reason")
            if reason:
                self.apps_layout.addWidget(QLabel(f"  Note: {reason}"))

            for step in primary.get("non_root_chat_steps") or []:
                self.apps_layout.addWidget(QLabel(f"  → {step}"))

            for target_key, target in (primary.get("targets") or {}).items():
                mark = "✓" if target.get("available") else "✗"
                reason = f" ({target.get('reason')})" if target.get("reason") else ""
                self.apps_layout.addWidget(
                    QLabel(f"    {mark} {target.get('label', target_key)}{reason}")
                )
        self.apps_layout.addStretch()

    def _populate_review(self) -> None:
        est = self.estimate or {}
        report = self.capability_report or {}
        stages = report.get("planned_stages") or []
        skipped = report.get("skipped_stages") or []
        stage_text = " → ".join(stage.replace("_", " ") for stage in stages) if stages else "Unknown"
        files_display = est.get("estimated_files_display") or (
            f"{est.get('estimated_files', 0):,}" if est.get("estimated_files") else "Pending inventory"
        )
        self.review_label.setText(
            "\n".join(
                [
                    f"Investigation: {report.get('investigation_label', 'Unknown')}",
                    f"Estimated files: {files_display}",
                    f"Estimated size: {est.get('estimated_bytes', 0) / (1024 * 1024):.1f} MB"
                    if est.get("estimated_bytes")
                    else "Estimated size: Unknown",
                    f"Estimated duration: {est.get('estimated_duration', 'Unknown')}",
                    f"Acquisition coverage: {report.get('acquisition_coverage_percent', 0)}%",
                    "",
                    f"Planned stages: {stage_text}",
                    f"Skipped stages: {', '.join(skipped) if skipped else 'None'}",
                ]
            )
        )

    @property
    def telemetry_queue(self) -> Optional[AcquisitionTelemetryQueue]:
        return self._telemetry_queue

    def stop_acquisition_telemetry(self) -> None:
        self._stop_telemetry_controller()

    def _start_acquisition(self) -> None:
        investigation_type = self.investigation_combo.currentData() or DEFAULT_INVESTIGATION_TYPE
        self._acquisition_completed = False
        self._pending_result = None
        self.acquire_progress.setValue(0)
        self.acquire_status.setText("Starting intelligent acquisition...")
        self.acquire_detail.clear()
        self.acquire_success_panel.hide()
        self.connector_post_panel.hide()
        self.finish_btn.hide()
        self.next_btn.setText("Next")
        self.next_btn.show()
        self.setWindowTitle("Intelligent Acquisition Manager")

        device_root = getattr(self.manager, "device_root", None)
        log_path = None
        summary_baseline = 0.0
        if device_root is not None:
            log_path = device_root / "logs" / "acquisition_ui.log"
            summary_path = device_root / "acquisition_summary.json"
            if summary_path.exists():
                try:
                    summary_baseline = summary_path.stat().st_mtime
                except OSError:
                    summary_baseline = 0.0
            self._start_completion_watch(device_root, summary_baseline)

        self._telemetry_queue = AcquisitionTelemetryQueue()
        self._telemetry_queue.push_progress(1, "Starting intelligent acquisition...")
        self._telemetry_controller = AcquisitionTelemetryController(
            self._telemetry_queue,
            progress_bar=self.acquire_progress,
            status_label=self.acquire_status,
            log_edit=self.acquire_detail,
            log_file_path=log_path,
            parent=self,
        )
        self._telemetry_controller.start()

        self._acq_thread = IntelligentAcquisitionThread(
            self.manager,
            investigation_type,
            self.capability_report,
            self._telemetry_queue,
            parent=self,
        )
        connect_queued(self._acq_thread.finished_ok, self._on_acquire_finished)
        connect_queued(self._acq_thread.failed, self._on_acquire_failed)
        connect_queued(self._acq_thread.finished, lambda: setattr(self, "_acq_thread", None))
        self._acq_thread.finished.connect(self._acq_thread.deleteLater)
        self._completion_ui_timer.start()
        self._acq_thread.start()

    def _poll_completion_ui(self) -> None:
        if self._acquisition_completed:
            self._completion_ui_timer.stop()
            return
        self.try_show_completion_from_disk()

    def _start_completion_watch(self, device_root, baseline_mtime: float) -> None:
        self._stop_completion_watch()
        self._completion_watch = AcquisitionCompletionWatchThread(device_root, baseline_mtime=baseline_mtime, parent=self)
        connect_queued(self._completion_watch.completion_detected, self._on_completion_detected_from_disk)
        self._completion_watch.start()

    def _stop_completion_watch(self) -> None:
        if self._completion_watch is not None:
            self._completion_watch.stop()
            if self._completion_watch.isRunning():
                self._completion_watch.wait(3000)
            self._completion_watch = None

    def _on_completion_detected_from_disk(self, result: Dict[str, Any]) -> None:
        if self._acquisition_completed:
            return
        self._on_acquire_finished(result)

    def try_show_completion_from_disk(self) -> bool:
        """Best-effort recovery when the wizard UI missed the completion signal."""
        device_root = getattr(self.manager, "device_root", None)
        if device_root is None:
            return False
        result = _load_completion_result(device_root)
        if result is None:
            return False
        self._on_acquire_finished(result)
        return True

    def _stop_telemetry_controller(self) -> None:
        if self._telemetry_controller is not None:
            self._telemetry_controller.stop()
            self._telemetry_controller = None
        self._telemetry_queue = None

    def _on_acquire_finished(self, result: Dict[str, Any]) -> None:
        if self._acquisition_completed:
            return
        self._stop_telemetry_controller()
        self._stop_completion_watch()
        QTimer.singleShot(0, lambda: self._complete_acquisition_on_main_thread(result))

    def _complete_acquisition_on_main_thread(self, result: Dict[str, Any]) -> None:
        if self._acquisition_completed:
            return
        self._acquisition_completed = True
        self._pending_result = result
        self._stop_telemetry_controller()
        self._completion_ui_timer.stop()

        try:
            self.acquire_progress.setValue(100)
        except (TypeError, AttributeError, ValueError):
            pass

        title, body = build_acquisition_success_message(result)
        self.setWindowTitle("Intelligent Acquisition Manager — Complete")
        self.acquire_status.setText(f"✓ {title}")
        self.acquire_success_title.setText(title)
        self.acquire_success_body.setText(body)
        self.acquire_success_panel.show()

        self.acquire_detail.append("[SUCCESS] Extraction complete")
        self._trim_acquire_detail()

        self.back_btn.setEnabled(False)
        self.next_btn.setText("Finish")
        self.next_btn.setEnabled(True)
        self.next_btn.show()
        self.cancel_btn.setText("Close")
        self.finish_btn.hide()

        if self.manager.should_prompt_connector_uninstall():
            self.connector_post_panel.show()
            self.connector_post_status.setText("Choose whether to uninstall the connector from the device.")
        else:
            self.connector_post_panel.hide()

        log_lifecycle(ACQUISITION_COMPLETE)

    def _on_finish_clicked(self) -> None:
        if not self._acquisition_completed:
            if not self.try_show_completion_from_disk():
                self.acquire_status.setText("Acquisition is still running…")
                return
        result = self._pending_result or {"status": "success", "summary": {}}
        if self.connector_post_panel.isVisible() and self.connector_uninstall_btn.isEnabled():
            self.connector_post_status.setText(
                "Tip: choose Uninstall or Keep Installed before finishing, or click Finish to decide later."
            )
        self.acquisition_finished.emit(result)

    def _on_connector_uninstall_choice(self, choice: str) -> None:
        self.connector_uninstall_btn.setEnabled(False)
        self.connector_keep_btn.setEnabled(False)
        self.connector_post_status.setText(
            "Removing connector from device…" if choice == "uninstall" else "Keeping connector installed…"
        )

        thread = QThread(self)
        worker = ConnectorUninstallWorker(self.manager, choice)
        worker.moveToThread(thread)
        connect_queued(thread.started, worker.run)

        def _done(uninstall_result: Dict[str, Any]) -> None:
            thread.quit()
            if uninstall_result.get("status") == "blocked":
                blockers = ", ".join(uninstall_result.get("blockers") or [])
                self.connector_post_status.setText(f"Connector uninstall blocked: {blockers}")
            elif uninstall_result.get("connector_removed"):
                self.connector_post_status.setText("MFT-Pro Connector removed from device.")
                self.acquire_detail.append("[INFO] MFT-Pro Connector removed from device.")
            else:
                self.connector_post_status.setText("MFT-Pro Connector kept installed on device.")
                self.acquire_detail.append("[INFO] MFT-Pro Connector kept installed.")
            self._trim_acquire_detail()
            self.connector_uninstall_btn.setEnabled(True)
            self.connector_keep_btn.setEnabled(True)

        connect_queued(worker.finished, _done)
        connect_queued(worker.finished, thread.quit)
        thread.finished.connect(thread.deleteLater)
        self._connector_uninstall_thread = thread
        thread.start()

    def finalize_wizard(self) -> None:
        """Close the wizard dialog after the dashboard completion flow finishes."""
        self._stop_telemetry_controller()
        self.accept()

    def _trim_acquire_detail(self) -> None:
        document = self.acquire_detail.document()
        excess = document.blockCount() - 200
        if excess <= 0:
            return
        cursor = QTextCursor(document.firstBlock())
        for _ in range(excess):
            if not cursor.movePosition(QTextCursor.MoveOperation.NextBlock):
                break
        cursor.movePosition(QTextCursor.MoveOperation.Start, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()

    def _on_acquire_failed(self, message: str) -> None:
        self._stop_telemetry_controller()
        self.acquire_status.setText(f"Acquisition failed: {message}")
        QTimer.singleShot(0, lambda: self._fail_acquisition_on_main_thread(message))

    def _fail_acquisition_on_main_thread(self, message: str) -> None:
        self.acquisition_finished.emit({"status": "error", "error": message})

    def _go_back(self) -> None:
        index = self.stack.currentIndex()
        if index > 0:
            self.stack.setCurrentIndex(index - 1)
            self._update_step_label()

    def _go_next(self) -> None:
        index = self.stack.currentIndex()
        if index == 7 and self._acquisition_completed:
            self._on_finish_clicked()
            return
        if index == 0:
            self._load_device_page()
        elif index == 1:
            self._load_connector_page()
        elif index == 2 and self.connector_choice is None:
            return
        elif index == 4 and not self.capability_report:
            self._start_capability_scan()
            return
        elif index == 5:
            self._populate_apps_page()
        elif index == 6:
            self._populate_review()
            self.stack.setCurrentIndex(7)
            self._update_step_label()
            self.next_btn.setEnabled(False)
            self.back_btn.setEnabled(False)
            self._start_acquisition()
            return

        if index < self.stack.count() - 1:
            self.stack.setCurrentIndex(index + 1)
        self._update_step_label()

    def _update_step_label(self) -> None:
        titles = [
            "Case Details",
            "Device Detection",
            "Forensic Connector",
            "Investigation Type",
            "Capability Scan",
            "Application Capabilities",
            "Review & Estimate",
            "Acquisition Progress",
        ]
        idx = self.stack.currentIndex()
        self.step_label.setText(f"Step {idx + 1} of {len(titles)} — {titles[idx]}")
        self.back_btn.setEnabled(idx > 0 and idx < 7)
        self.cancel_btn.setEnabled(True)
        self.cancel_btn.setVisible(True)
