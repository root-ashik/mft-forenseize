import json
import re
import sys
from pathlib import Path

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
from database.case_manager import create_device_record, get_device_record
from ui.acquisition_wizard import AcquisitionWizard
from ui.case_dialog import CaseDialog
from ui.device_panel import DevicePanel
from ui.conversation_viewer import ConversationViewer
from ui.evidence_viewer import EvidenceViewer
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
    progress = Signal(int, str)
    telemetry = Signal(object)
    log = Signal(str)
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, manager):
        super().__init__()
        self.manager = manager

    def run(self):
        try:
            self.manager.set_progress_callback(self._handle_progress)
            self.manager.set_telemetry_callback(self._handle_telemetry)
            self.manager.set_log_callback(self.log.emit)
            result = self.manager.run_full_acquisition()
            self.finished.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))

    def _handle_progress(self, value, detail):
        self.progress.emit(value, detail or "")

    def _handle_telemetry(self, telemetry):
        self.telemetry.emit(telemetry)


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
        self._pending_device_root = None
        self.evidence_viewer = None
        self.timeline_viewer = None
        self._build_ui()
        self.refresh_timer.start()
        self.check_device()
        self._refresh_resume_banner()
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
            f"Application: {getattr(telemetry, 'current_application', '') or telemetry.collector or '—'}",
            f"Artifact: {getattr(telemetry, 'current_artifact', '') or '—'}",
            f"Files: {telemetry.files_done} / {telemetry.files_total} ({remaining_files} remaining)",
            f"Bytes copied: {self._format_size(telemetry.bytes_done)}",
            f"Remaining: {self._format_size(max((telemetry.bytes_total or 0) - (telemetry.bytes_done or 0), 0))}",
            f"Speed: {self._format_speed(telemetry.speed_bytes_per_sec)}",
            f"ETA: {self._format_eta(telemetry.eta_seconds)}",
            f"Elapsed: {getattr(telemetry, 'elapsed_seconds', 0):.0f}s",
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

    def _update_results_card(self, summary):
        self.summary_files_value.setText(str(summary.get("files_acquired", 0)))
        self.summary_folders_value.setText(str(summary.get("folders_acquired", 0)))
        self.summary_size_value.setText(self._format_size(summary.get("total_size", 0)))
        self.summary_hashes_value.setText(str(summary.get("hashes_generated", 0)))

        evidence_dir = self._build_case_path() / "devices" / (self.current_device or "device_1") / "evidence"
        evidence_index_path = self._build_case_path() / "devices" / (self.current_device or "device_1") / "evidence_index.json"
        evidence_count = sum(1 for item in evidence_dir.rglob("*") if item.is_file()) if evidence_dir.exists() else 0

        evidence_items = []
        categories = set()
        if self.current_case and self.current_device:
            evidence_items = self.evidence_manager.get_evidence_by_device(self.current_case, self.current_device)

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
        self.evidence_count_value.setText(str(evidence_count if evidence_count else len(evidence_items)))
        self.evidence_size_value.setText(self._format_size(total_evidence_size))
        self.hash_count_value.setText(str(len(evidence_items)))
        self.category_count_value.setText(str(len(categories)))

    def open_evidence_viewer(self):
        if not self.current_case:
            QMessageBox.warning(self, "No Case Selected", "Open or create a case to view evidence.")
            return

        self.evidence_viewer = EvidenceViewer(case_number=self.current_case, device_uid=self.current_device)
        self.evidence_viewer.start_acquisition_requested.connect(self._handle_start_acquisition_from_viewer)
        self.evidence_viewer.show()
        self.evidence_viewer.raise_()
        self.evidence_viewer.activateWindow()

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

        self.conversation_viewer = ConversationViewer(case_number=self.current_case, device_uid=self.current_device)
        self.conversation_viewer.show()
        self.conversation_viewer.raise_()
        self.conversation_viewer.activateWindow()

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
        wizard.acquisition_finished.connect(lambda result: self._on_wizard_acquisition_finished(result, device_root))
        if wizard.exec() != QDialog.DialogCode.Accepted:
            self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)
            return

    def _on_wizard_acquisition_finished(self, result, device_root):
        if result.get("status") != "success":
            self._append_log(f"[ERROR] Acquisition ended with error: {result.get('error', 'Acquisition failed')}")
            QMessageBox.critical(self, "Acquisition Failed", f"The acquisition failed: {result.get('error', 'Acquisition failed')}")
        else:
            self._append_log("[SUCCESS] Acquisition complete")
            summary = result.get("summary", {})
            self._update_results_card(summary)
            self._update_coverage_display(summary.get("coverage_report", {}))
            quality = summary.get("quality_score", {})
            if quality:
                self.coverage_label.setText(
                    self.coverage_label.text()
                    + f"\n\nQuality Score: {quality.get('score', 0)}/100 ({quality.get('grade', '-')})"
                )
            QMessageBox.information(self, "Acquisition Complete", "The acquisition completed successfully.")
        self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)

    def _start_acquisition_legacy(self, manager, device_root):
        self._pending_device_root = device_root
        self.acquisition_thread = QThread(self)
        self.acquisition_worker = AcquisitionWorker(manager)
        self.acquisition_worker.moveToThread(self.acquisition_thread)

        self.acquisition_thread.started.connect(self.acquisition_worker.run)
        self.acquisition_worker.progress.connect(self._on_acquisition_progress)
        self.acquisition_worker.telemetry.connect(self._on_acquisition_telemetry)
        self.acquisition_worker.log.connect(self._append_log)
        self.acquisition_worker.finished.connect(self._on_acquisition_finished)
        self.acquisition_worker.failed.connect(self._on_acquisition_failed)

        # `finished`/`failed` here are connected to bound QThread/QObject
        # slots (not lambdas) so Qt can correctly detect that the worker
        # lives on `acquisition_thread` while `self` lives on the GUI
        # thread, and queues them appropriately. Cleanup only happens once
        # `acquisition_thread.finished` fires, i.e. after the thread's
        # event loop has actually stopped -- this avoids deleting a QThread
        # that is still running and avoids a thread ever waiting on itself.
        self.acquisition_worker.finished.connect(self.acquisition_thread.quit)
        self.acquisition_worker.failed.connect(self.acquisition_thread.quit)
        self.acquisition_thread.finished.connect(self._on_acquisition_thread_finished)

        self.acquisition_thread.start()

    def _on_acquisition_thread_finished(self):
        """Release the worker/thread once the thread's event loop has exited."""
        if self.acquisition_worker is not None:
            self.acquisition_worker.deleteLater()
            self.acquisition_worker = None
        if self.acquisition_thread is not None:
            self.acquisition_thread.deleteLater()
            self.acquisition_thread = None

    def _on_acquisition_finished(self, result):
        device_root = self._pending_device_root
        if result.get("status") != "success":
            self._append_log(f"[ERROR] Acquisition ended with error: {result.get('error', 'Acquisition failed')}")
            QMessageBox.critical(self, "Acquisition Failed", f"The acquisition failed: {result.get('error', 'Acquisition failed')}")
        else:
            self._append_log("[SUCCESS] Acquisition complete")
            summary = result.get("summary", {})
            self._update_results_card(summary)
            self._update_coverage_display(summary.get("coverage_report", {}))
            self._append_log(f"[INFO] Total Evidence Files: {self.evidence_count_value.text()}")
            self._append_log(f"[INFO] Total Evidence Size: {self.evidence_size_value.text()}")
            self._append_log(f"[INFO] Total Hashes: {self.hash_count_value.text()}")

            metadata_path = device_root / "metadata.json"
            manifest_path = device_root / "hashes" / "manifest.json"
            log_path = device_root / "logs" / "acquisition.log"

            self._append_log(f"[INFO] Verified metadata.json: {'YES' if metadata_path.exists() else 'NO'}")
            self._append_log(f"[INFO] Verified manifest.json: {'YES' if manifest_path.exists() else 'NO'}")
            self._append_log(f"[INFO] Verified acquisition.log: {'YES' if log_path.exists() else 'NO'}")
            QMessageBox.information(self, "Acquisition Complete", "The acquisition completed successfully.")
        self.extract_btn.setEnabled(bool(self.current_case) and self.device_connected)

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