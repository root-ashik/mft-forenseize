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
from database.case_manager import create_device_record, get_device_record
from ui.acquisition_wizard import AcquisitionWizard
from ui.acquisition_completion_dialog import AcquisitionCompletionDialog, CompletionAction
from ui.acquisition_completion_pipeline import run_acquisition_completion_pipeline
from ui.acquisition_lifecycle import ACQUISITION_START, log_lifecycle
from ui.evidence_viewer_launcher import open_evidence_viewer_safe
from ui.device_resolver import resolve_device_uid
from ui.case_dialog import CaseDialog
from ui.device_panel import DevicePanel
from ui.conversation_viewer import ConversationViewer
from ui.reports_view import ReportsView
from ui.settings import SettingsView
from ui.timeline_viewer import TimelineViewer
from ui.validation_viewer import ValidationViewer
from ui.acquisition_diagnostics_viewer import AcquisitionDiagnosticsViewer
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
        self.setWindowTitle("MFT-Pro Professional Forensic Suite")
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
        self.nav_buttons = []
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(5000)
        self.refresh_timer.timeout.connect(self.refresh_device_status)
        self.acquisition_thread = None
        self.acquisition_worker = None
        self._telemetry_queue: Optional[AcquisitionTelemetryQueue] = None
        self._telemetry_controller: Optional[AcquisitionTelemetryController] = None
        self._pending_device_root = None
        self.evidence_viewer = None
        self.timeline_viewer = None
        self._active_wizard = None
        self._build_ui()
        self.refresh_timer.start()
        self.check_device()
        self._restore_saved_device_context()
        self._refresh_resume_banner()
        self._load_existing_acquisition_summary()
        self._check_connector_crash_recovery()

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

        main_layout.addWidget(self._create_sidebar())

        self.workspace = QStackedWidget(self)
        self.dashboard_page = self._create_dashboard_page()
        self.device_page = self._create_device_page()
        self.reports_page = ReportsView(self.case_data, self)
        self.settings_page = SettingsView(self)
        self.workspace.addWidget(self.dashboard_page)
        self.workspace.addWidget(self.device_page)
        self.workspace.addWidget(self.reports_page)
        self.workspace.addWidget(self.settings_page)
        main_layout.addWidget(self.workspace, stretch=1)

    def _create_sidebar(self):
        sidebar = QFrame(self)
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(260)
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(18, 22, 18, 18)
        sidebar_layout.setSpacing(10)

        title = QLabel("MFT-Pro")
        title.setObjectName("app-title")
        subtitle = QLabel("Forensic Suite")
        subtitle.setObjectName("subtitle")
        sidebar_layout.addWidget(title)
        sidebar_layout.addWidget(subtitle)
        sidebar_layout.addSpacing(16)

        nav_items = [
            ("▦", "Dashboard", lambda: self._switch_page(0)),
            ("ℹ", "Device Information", lambda: self._switch_page(1)),
            ("⇩", "Extraction", lambda: self._switch_page(0)),
            ("◫", "Evidence Viewer", self.open_evidence_viewer),
            ("◷", "Timeline", self.open_timeline_viewer),
            ("💬", "Conversations", self.open_conversation_viewer),
            ("✓", "Validation Lab", self.open_validation_viewer),
            ("⎈", "Diagnostics", self.open_diagnostics_viewer),
            ("▤", "Reports", lambda: self._switch_page(2)),
            ("⚙", "Settings", lambda: self._switch_page(3)),
            ("+", "New Case", self.open_case_dialog),
        ]

        for index, (icon, text, callback) in enumerate(nav_items):
            button = QPushButton(f"{icon}  {text}")
            button.setObjectName("nav-btn")
            button.setCheckable(True)
            button.clicked.connect(callback)
            button.clicked.connect(lambda _checked=False, btn=button: self._activate_nav(btn))
            if index == 0:
                button.setChecked(True)
            self.nav_buttons.append(button)
            sidebar_layout.addWidget(button)

        sidebar_layout.addStretch()
        footer = QLabel("Evidence workspace ready")
        footer.setObjectName("muted")
        sidebar_layout.addWidget(footer)
        return sidebar

    def _activate_nav(self, active_button):
        for button in self.nav_buttons:
            button.setChecked(button is active_button)

    def _switch_page(self, index):
        self.workspace.setCurrentIndex(index)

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
        title = QLabel("Forensic Dashboard")
        title.setObjectName("page-title")
        subtitle = QLabel("Case status, device readiness, and acquisition controls.")
        subtitle.setObjectName("subtitle")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        header.addLayout(title_block)
        header.addStretch()
        self.check_device_btn = QPushButton("Connect Device")
        self.check_device_btn.clicked.connect(self.check_device)
        header.addWidget(self.check_device_btn)
        layout.addLayout(header)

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

    def _create_device_page(self):
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)
        title = QLabel("Device Information")
        title.setObjectName("page-title")
        subtitle = QLabel("Connected device identity and acquisition readiness.")
        subtitle.setObjectName("subtitle")
        layout.addWidget(title)
        layout.addWidget(subtitle)
        self.device_panel = DevicePanel(self)
        layout.addWidget(self.device_panel)
        layout.addStretch()
        return page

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
        self.view_evidence_btn = QPushButton("View Evidence")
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
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view evidence.")
            return

        viewer, opened = open_evidence_viewer_safe(
            self,
            case_number=self.current_case,
            device_uid=self._effective_device_id(),
            existing_viewer=self.evidence_viewer,
        )
        if viewer is not None:
            if viewer.device_uid:
                self.current_device = viewer.device_uid
            viewer.start_acquisition_requested.connect(self._handle_start_acquisition_from_viewer)
            self.evidence_viewer = viewer

    def open_timeline_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view its timeline.")
            return

        self.timeline_viewer = TimelineViewer(case_number=self.current_case, device_uid=self.current_device)
        self.timeline_viewer.show()
        self.timeline_viewer.raise_()
        self.timeline_viewer.activateWindow()

    def open_conversation_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view conversations.")
            return

        from ui.whatsapp_prepare_worker import run_whatsapp_prepare_async

        def _on_prepared(ready: bool, message: str) -> None:
            if not ready:
                if message:
                    QMessageBox.information(self, "WhatsApp Backup", message)
                return
            self.conversation_viewer = ConversationViewer(case_number=self.current_case, device_uid=self.current_device)
            self.conversation_viewer.show()
            self.conversation_viewer.raise_()
            self.conversation_viewer.activateWindow()

        run_whatsapp_prepare_async(
            self,
            case_number=self.current_case,
            device_uid=self.current_device or "",
            on_complete=_on_prepared,
            progress_title="Loading Conversations",
        )

    def open_validation_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view validation reports.")
            return

        self.validation_viewer = ValidationViewer(case_number=self.current_case, device_uid=self.current_device)
        self.validation_viewer.show()
        self.validation_viewer.raise_()
        self.validation_viewer.activateWindow()

    def open_diagnostics_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view acquisition diagnostics.")
            return

        self.diagnostics_viewer = AcquisitionDiagnosticsViewer(case_number=self.current_case, device_uid=self.current_device)
        self.diagnostics_viewer.show()
        self.diagnostics_viewer.raise_()
        self.diagnostics_viewer.activateWindow()

    def _handle_start_acquisition_from_viewer(self):
        """Bring the dashboard forward and trigger acquisition from the evidence viewer's empty state."""
        if self.evidence_viewer is not None:
            self.evidence_viewer.close()
        self._switch_page(0)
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
            self._switch_page(2)
            self.show()
            self.raise_()
            self.activateWindow()
        elif action == CompletionAction.START_NEW_ACQUISITION:
            QTimer.singleShot(0, self.acquire_device)
        elif action == CompletionAction.EXIT_APPLICATION:
            QApplication.quit()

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
        self.device_panel.update_device_info(info)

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