"""Intelligent Acquisition Manager wizard (Phase 7.7)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtCore import QThread, QObject, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.acquisition.estimate import estimate_acquisition
from core.acquisition.investigation_types import DEFAULT_INVESTIGATION_TYPE, list_investigation_types
from core.extraction_manager import ExtractionManager
from database.case_manager import load_case
from core.debug.crash_handler import wrap_qthread_worker_run
from ui.connector_prompts import prompt_connector_uninstall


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
            self.progress.emit("Scanning device capabilities...")
            report = self.manager.scan_capabilities(investigation_type=self.investigation_type)
            self.finished.emit(report)
        except Exception as exc:
            self.failed.emit(str(exc))


class IntelligentAcquisitionWorker(QObject):
    progress = Signal(int, str)
    telemetry = Signal(object)
    log = Signal(str)
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, manager: ExtractionManager, investigation_type: str, capability_report: Dict[str, Any]):
        super().__init__()
        self.manager = manager
        self.investigation_type = investigation_type
        self.capability_report = capability_report

    def run(self) -> None:
        try:
            self.manager.set_progress_callback(lambda v, d: self.progress.emit(v, d or ""))
            self.manager.set_telemetry_callback(self.telemetry.emit)
            self.manager.set_log_callback(self.log.emit)
            result = self.manager.run_intelligent_acquisition(
                investigation_type=self.investigation_type,
                capability_report=self.capability_report,
            )
            self.finished.emit(result)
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
        self._acq_thread: Optional[QThread] = None
        self._acq_worker: Optional[IntelligentAcquisitionWorker] = None

        self.setWindowTitle("Intelligent Acquisition Manager")
        self.resize(920, 720)
        self._build_ui()
        self._load_case_page()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        self.step_label = QLabel("Step 1 of 8 — Case Details")
        self.step_label.setObjectName("section-title")
        layout.addWidget(self.step_label)

        self.stack = QStackedWidget(self)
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
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        nav.addWidget(self.back_btn)
        nav.addStretch()
        nav.addWidget(self.cancel_btn)
        nav.addWidget(self.next_btn)
        layout.addLayout(nav)

    def _card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        card.setLayout(QVBoxLayout())
        return card

    def _build_case_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        card = self._card()
        self.case_summary = QLabel()
        self.case_summary.setWordWrap(True)
        card.layout().addWidget(self.case_summary)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _build_device_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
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
        return page

    def _build_connector_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        card = self._card()
        self.connector_message = QLabel()
        self.connector_message.setWordWrap(True)
        self.connector_status = QLabel("")
        self.connector_status.setObjectName("muted")
        card.layout().addWidget(self.connector_message)
        card.layout().addWidget(self.connector_status)

        actions = QHBoxLayout()
        self.connector_install_btn = QPushButton("Install")
        self.connector_install_btn.setObjectName("primary-btn")
        self.connector_install_btn.clicked.connect(self._on_connector_install)
        self.connector_skip_btn = QPushButton("Skip")
        self.connector_skip_btn.clicked.connect(self._on_connector_skip)
        actions.addWidget(self.connector_install_btn)
        actions.addWidget(self.connector_skip_btn)
        actions.addStretch()
        card.layout().addLayout(actions)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _load_connector_page(self) -> None:
        if self.manager.connector_is_installed():
            self.connector_message.setText(
                "The MFT-Pro Forensic Connector is already installed on this device.\n\n"
                "It will be used during acquisition to collect additional Android artifacts."
            )
            self.connector_status.setText("Status: installed")
            self.connector_choice = "installed"
            self.connector_install_btn.setEnabled(False)
            self.connector_skip_btn.setEnabled(False)
            self.next_btn.setEnabled(True)
            return

        self.connector_message.setText(
            "The MFT-Pro Forensic Connector can collect additional Android artifacts "
            "that are not available through standard ADB acquisition.\n\n"
            "Do you want to install the temporary MFT-Pro Connector on this device?"
        )
        self.connector_status.setText("")
        self.connector_choice = None
        self.connector_install_btn.setEnabled(True)
        self.connector_skip_btn.setEnabled(True)
        self.next_btn.setEnabled(False)

    def _on_connector_install(self) -> None:
        result = self.manager.prepare_connector("install")
        status = result.get("status", "error")
        if status in {"success", "already_installed"}:
            version = result.get("version", "")
            self.connector_status.setText(f"Installed successfully{f' (v{version})' if version else ''}.")
            self.connector_choice = "install"
            self.next_btn.setEnabled(True)
        else:
            error = result.get("error", "Installation failed")
            self.connector_status.setText(f"Install failed: {error}. Continuing without connector.")
            self.connector_choice = "skip"
            self.connector_install_btn.setEnabled(False)
            self.connector_skip_btn.setEnabled(False)
            self.next_btn.setEnabled(True)

    def _on_connector_skip(self) -> None:
        self.manager.prepare_connector("skip")
        self.connector_status.setText("Skipped — acquisition will continue without the connector.")
        self.connector_choice = "skip"
        self.connector_install_btn.setEnabled(False)
        self.connector_skip_btn.setEnabled(False)
        self.next_btn.setEnabled(True)

    def _build_scan_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        card = self._card()
        self.scan_status = QLabel("Click Next to begin capability scan.")
        self.scan_progress = QProgressBar()
        self.scan_progress.setRange(0, 0)
        card.layout().addWidget(self.scan_status)
        card.layout().addWidget(self.scan_progress)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _build_investigation_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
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
        return page

    def _build_apps_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        self.apps_layout = QVBoxLayout(inner)
        scroll.setWidget(inner)
        layout.addWidget(scroll)
        return page

    def _build_review_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        card = self._card()
        self.review_label = QLabel()
        self.review_label.setWordWrap(True)
        card.layout().addWidget(self.review_label)
        layout.addWidget(card)
        layout.addStretch()
        return page

    def _build_progress_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        card = self._card()
        self.acquire_progress = QProgressBar()
        self.acquire_status = QLabel("Waiting to start acquisition...")
        self.acquire_detail = QTextEdit()
        self.acquire_detail.setReadOnly(True)
        self.acquire_detail.setMinimumHeight(200)
        card.layout().addWidget(self.acquire_status)
        card.layout().addWidget(self.acquire_progress)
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
        self.device_details = self.manager.probe_device()
        merged = {**self.device_info, **self.device_details}
        for key, widget in self.device_fields.items():
            widget.setText(str(merged.get(key, "—")))

    def _start_capability_scan(self) -> None:
        investigation_type = self.investigation_combo.currentData() or DEFAULT_INVESTIGATION_TYPE
        self.scan_status.setText("Running capability scan (no files copied)...")
        self.scan_progress.setRange(0, 0)
        self._scan_thread = QThread(self)
        self._scan_worker = CapabilityScanWorker(self.manager, investigation_type)
        wrap_qthread_worker_run(self._scan_worker)
        self._scan_worker.moveToThread(self._scan_thread)
        self._scan_thread.started.connect(self._scan_worker.run)
        self._scan_worker.finished.connect(self._on_scan_finished)
        self._scan_worker.failed.connect(self._on_scan_failed)
        self._scan_worker.progress.connect(lambda m: self.scan_status.setText(m))
        self._scan_worker.finished.connect(self._scan_thread.quit)
        self._scan_worker.failed.connect(self._scan_thread.quit)
        self._scan_thread.start()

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

        messaging = self.capability_report.get("messaging") or {}
        for app_key, app_data in messaging.items():
            packages = app_data.get("packages") or {}
            primary = packages.get(app_key) or next(iter(packages.values()), {})
            title = QLabel(f"<b>{app_key.title()}</b>")
            self.apps_layout.addWidget(title)
            if not primary.get("installed"):
                self.apps_layout.addWidget(QLabel(f"  Not installed — {primary.get('reason', '')}"))
                continue
            for target_key, target in (primary.get("targets") or {}).items():
                mark = "✓" if target.get("available") else "✗"
                reason = f" ({target.get('reason')})" if target.get("reason") else ""
                extras = "  WAL/SHM ✓" if target.get("wal_shm") else ""
                self.apps_layout.addWidget(
                    QLabel(f"  {mark} {target.get('label', target_key)}{extras}{reason}")
                )
        self.apps_layout.addStretch()

    def _populate_review(self) -> None:
        est = self.estimate or {}
        self.review_label.setText(
            "\n".join(
                [
                    f"Estimated files: {est.get('estimated_files', 0):,}",
                    f"Estimated size: {est.get('estimated_bytes', 0) / (1024 * 1024):.1f} MB",
                    f"Estimated duration: {est.get('estimated_duration', '—')}",
                    "",
                    "Pipeline: discovery → inventory → queue → stream → hash → register → parse → timeline → trails",
                ]
            )
        )

    def _start_acquisition(self) -> None:
        investigation_type = self.investigation_combo.currentData() or DEFAULT_INVESTIGATION_TYPE
        self.acquire_progress.setValue(0)
        self.acquire_status.setText("Starting intelligent acquisition...")
        self._acq_thread = QThread(self)
        self._acq_worker = IntelligentAcquisitionWorker(self.manager, investigation_type, self.capability_report)
        wrap_qthread_worker_run(self._acq_worker)
        self._acq_worker.moveToThread(self._acq_thread)
        self._acq_thread.started.connect(self._acq_worker.run)
        self._acq_worker.progress.connect(self._on_acquire_progress)
        self._acq_worker.telemetry.connect(self._on_acquire_telemetry)
        self._acq_worker.log.connect(lambda m: self.acquire_detail.append(m))
        self._acq_worker.finished.connect(self._on_acquire_finished)
        self._acq_worker.failed.connect(self._on_acquire_failed)
        self._acq_worker.finished.connect(self._acq_thread.quit)
        self._acq_worker.failed.connect(self._acq_thread.quit)
        self._acq_thread.start()

    def _on_acquire_progress(self, value: int, detail: str) -> None:
        self.acquire_progress.setValue(value)
        if detail:
            self.acquire_status.setText(detail)

    def _on_acquire_telemetry(self, telemetry) -> None:
        self.acquire_progress.setValue(telemetry.percent)
        remaining_bytes = max((telemetry.bytes_total or 0) - (telemetry.bytes_done or 0), 0)
        lines = [
            f"Stage: {getattr(telemetry, 'current_stage', '') or getattr(telemetry, 'phase', 'acquisition')}",
            f"Application: {getattr(telemetry, 'current_application', '') or telemetry.collector or '—'}",
            f"Artifact: {getattr(telemetry, 'current_artifact', '') or '—'}",
            f"File: {getattr(telemetry, 'current_file', '') or '—'}",
            f"Speed: {telemetry.speed_bytes_per_sec / (1024 * 1024):.2f} MB/s" if telemetry.speed_bytes_per_sec else "Speed: —",
            f"ETA: {telemetry.eta_seconds or '—'}s",
            f"Elapsed: {getattr(telemetry, 'elapsed_seconds', 0):.0f}s",
            f"Remaining: {remaining_bytes / (1024 * 1024):.1f} MB",
            f"Files: {telemetry.files_done}/{telemetry.files_total}",
        ]
        self.acquire_status.setText("\n".join(lines))

    def _on_acquire_finished(self, result: Dict[str, Any]) -> None:
        self.acquire_progress.setValue(100)
        self.acquire_status.setText("Acquisition complete.")

        if self.manager.should_prompt_connector_uninstall():
            choice = prompt_connector_uninstall(self)
            uninstall_result = self.manager.safe_uninstall_connector(choice)
            if uninstall_result.get("status") == "blocked":
                blockers = ", ".join(uninstall_result.get("blockers") or [])
                self.acquire_detail.append(f"[INFO] Connector uninstall blocked: {blockers}")
            elif uninstall_result.get("connector_removed"):
                self.acquire_detail.append("[INFO] MFT-Pro Connector removed from device.")
            else:
                self.acquire_detail.append("[INFO] MFT-Pro Connector kept installed.")

        self.acquisition_finished.emit(result)
        self.accept()

    def _on_acquire_failed(self, message: str) -> None:
        self.acquire_status.setText(f"Acquisition failed: {message}")

    def _go_back(self) -> None:
        index = self.stack.currentIndex()
        if index > 0:
            self.stack.setCurrentIndex(index - 1)
            self._update_step_label()

    def _go_next(self) -> None:
        index = self.stack.currentIndex()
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
