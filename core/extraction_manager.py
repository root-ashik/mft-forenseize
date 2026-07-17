"""Public controller for device acquisition.

``ExtractionManager`` is the stable entry point the UI and tests use. It
owns case/device identity, the acquisition log buffer, and the
progress/log callback wiring, and delegates the actual work for each
artifact type to collector classes managed by
:class:`core.acquisition.engine.AcquisitionEngine`.

This mirrors the original monolithic implementation's behavior and
public API exactly (folder layout, log message formats, stage
percentages, module-level convenience functions) -- only the internal
organization changed as part of the Phase 1 architecture cleanup.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from core.acquisition.capability_scan import run_capability_scan, write_capability_report
from core.acquisition.device_probe import probe_device_details
from core.acquisition.engine import AcquisitionEngine
from core.acquisition.estimate import estimate_acquisition
from core.acquisition.investigation_types import DEFAULT_INVESTIGATION_TYPE, investigation_stages
from core.acquisition.pipeline import PipelineProgress
from core.acquisition.profiles import DEFAULT_PROFILE
from core.acquisition.telemetry import ProgressTelemetry
from core.adb_manager import DISCOVERY_TIMEOUT, PULL_TIMEOUT, SHORT_TIMEOUT
from core.connector.manager import ConnectorLifecycleManager
from core.connector.lifecycle import is_connector_installed
from core.connector.persistence import load_connector_record
from core.debug.context import runtime_context
from core.debug.safe_ui import safe_callback
from database.case_manager import add_custody_event, load_case


class ExtractionManager:
    """Orchestrates a full device acquisition using per-artifact collectors."""

    def __init__(
        self,
        adb_manager: Any,
        case_path: str,
        device_id: Optional[str] = None,
        case_number: Optional[str] = None,
        db_path: Optional[str] = None,
    ) -> None:
        """Set up the acquisition workspace for one device.

        ``db_path`` is optional and defaults to the shared application
        database (``None`` -> ``database.mft_database.get_db()``); tests
        that need an isolated evidence database (so they never touch the
        real ``mft_evidence.db``) can pass an explicit path instead.
        """
        self.adb_manager = adb_manager
        self.case_path = Path(case_path)
        self.case_number = case_number or self.case_path.name
        self.device_id = device_id or "device_1"
        self.device_root = self.case_path / "devices" / self.device_id
        self.evidence_root = self.device_root / "evidence"
        self.progress_callback: Optional[Callable[[int, Optional[str]], None]] = None
        self.log_callback: Optional[Callable[[str], None]] = None
        self.telemetry_callback: Optional[Callable[[ProgressTelemetry], None]] = None
        self.logs: List[str] = []
        self.evidence_index: List[Dict[str, Any]] = []
        self.device_root.mkdir(parents=True, exist_ok=True)
        self.evidence_root.mkdir(parents=True, exist_ok=True)
        self._prepare_structure()

        self.engine = AcquisitionEngine(
            adb_manager=self.adb_manager,
            case_number=self.case_number,
            device_id=self.device_id,
            device_root=self.device_root,
            evidence_root=self.evidence_root,
            evidence_index=self.evidence_index,
            log=self._log,
            diagnostic=self._diagnostic,
            write_log=self._write_log,
            short_timeout=SHORT_TIMEOUT,
            discovery_timeout=DISCOVERY_TIMEOUT,
            pull_timeout=PULL_TIMEOUT,
            db_path=db_path,
        )
        runtime_context.bind_acquisition(
            case_number=self.case_number,
            device_id=self.device_id,
            case_path=self.case_path,
            device_root=self.device_root,
        )
        runtime_context.register_recovery_callback(self._emergency_recovery)
        self._connector_manager: Optional[ConnectorLifecycleManager] = None

    @property
    def connector_manager(self) -> ConnectorLifecycleManager:
        if self._connector_manager is None:
            self._connector_manager = ConnectorLifecycleManager(
                run_adb=self.engine.run_adb,
                device_root=self.device_root,
                evidence_root=self.evidence_root,
                evidence_index=self.evidence_index,
                case_number=self.case_number,
                device_id=self.device_id,
                log=self._log,
                register_evidence=self.engine._register_evidence_entry,
            )
        return self._connector_manager

    def connector_is_installed(self) -> bool:
        return self.connector_manager.is_installed()

    def check_connector_apk(self) -> Dict[str, Any]:
        """Fast local check whether the bundled connector APK is present."""
        return self.connector_manager.check_apk()

    def check_connector_permissions(self) -> Dict[str, Any]:
        """Check whether the on-device connector has required runtime permissions."""
        from core.connector.permissions import check_connector_permissions

        return check_connector_permissions(self.engine.run_adb)

    def launch_connector_app(self) -> Dict[str, Any]:
        """Bring the connector companion app to the foreground on the phone."""
        from core.connector.install_workflow import launch_connector_app

        return launch_connector_app(self.engine.run_adb)

    def prepare_connector(self, investigator_choice: str) -> Dict[str, Any]:
        """Install or skip the forensic connector during device preparation."""
        return self.connector_manager.prepare_install(investigator_choice)

    def should_prompt_connector_uninstall(self) -> bool:
        """True when connector was installed and removal has not been decided."""
        record = load_connector_record(self.device_root)
        if not record.connector_installed or record.install_skipped:
            return False
        if record.connector_removed is not None:
            return False
        return is_connector_installed(self.engine.run_adb)

    def safe_uninstall_connector(self, investigator_choice: str) -> Dict[str, Any]:
        """Uninstall connector only after full workflow completion (post-success)."""
        result = self.connector_manager.safe_uninstall(investigator_choice)
        self._refresh_connector_summary_fields()
        return result

    def remove_connector_after_crash(self, investigator_choice: str) -> Dict[str, Any]:
        """Remove orphaned connector after a failed acquisition (explicit investigator choice)."""
        from core.connector.lifecycle import uninstall_connector

        if investigator_choice != "remove":
            record = load_connector_record(self.device_root)
            record.investigator_removal_choice = "keep"
            from core.connector.persistence import save_connector_record

            save_connector_record(self.device_root, record)
            return {"status": "kept", "connector_removed": False}
        result = uninstall_connector(
            self.engine.run_adb,
            self.device_root,
            investigator_choice="uninstall",
        )
        self._refresh_connector_summary_fields()
        return result

    def _refresh_connector_summary_fields(self) -> None:
        summary_path = self.device_root / "acquisition_summary.json"
        if not summary_path.exists():
            return
        import json

        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        summary.update(self.connector_manager.summary_fields())
        self._write_json(summary_path, summary)

    def _connector_collect_callback(self) -> Dict[str, Any]:
        record = load_connector_record(self.device_root)
        if record.install_skipped and not record.connector_installed:
            return {"status": "skipped", "reason": "investigator skipped install"}
        if not is_connector_installed(self.engine.run_adb):
            return {"status": "skipped", "reason": "connector not on device"}
        self._log("INFO", "Starting connector acquisition")

        def _connector_progress(percent: int, message: str) -> None:
            self._emit_progress(percent, message)

        return self.connector_manager.collect_and_merge(progress_callback=_connector_progress)

    def _emergency_recovery(self, exc_type, exc_value, exc_tb) -> None:
        """Flush partial evidence and logs when acquisition crashes."""
        try:
            self._write_evidence_index()
            self._write_log("Emergency Recovery", "crash recovery flush")
        except Exception:
            pass

    def set_progress_callback(self, callback: Callable[[int, Optional[str]], None]) -> "ExtractionManager":
        self.progress_callback = callback
        return self

    def set_log_callback(self, callback: Callable[[str], None]) -> "ExtractionManager":
        self.log_callback = callback
        return self

    def set_telemetry_callback(self, callback: Optional[Callable[[ProgressTelemetry], None]]) -> "ExtractionManager":
        """Register an additive, opt-in listener for rich per-file acquisition telemetry.

        This is separate from :meth:`set_progress_callback` /
        :meth:`set_log_callback` (which ``ui/dashboard.py`` depends on
        today and which are unchanged); nothing currently subscribes to
        this channel.
        """
        self.telemetry_callback = callback
        return self

    @safe_callback("pipeline_telemetry")
    def _handle_pipeline_progress(self, progress: PipelineProgress) -> None:
        self._emit_progress(progress.percent, progress.message)
        if self.telemetry_callback:
            try:
                self.telemetry_callback(
                    ProgressTelemetry(
                        stage_number=0,
                        stage_count=0,
                        collector=progress.current_collector,
                        files_done=progress.files_done,
                        files_total=progress.files_total,
                        bytes_done=progress.bytes_done,
                        bytes_total=progress.bytes_total,
                        speed_bytes_per_sec=progress.speed_bytes_per_sec,
                        eta_seconds=progress.eta_seconds,
                        percent=progress.percent,
                        message=progress.message,
                        phase=progress.phase,
                        current_file=progress.current_file,
                        folders_discovered=progress.folders_discovered,
                        current_stage=progress.current_stage,
                        current_application=progress.current_application,
                        current_artifact=progress.current_artifact,
                        elapsed_seconds=progress.elapsed_seconds,
                        transferred_files=progress.files_done,
                        overall_stage=getattr(progress, "overall_stage", "") or progress.phase,
                        stage_percent=getattr(progress, "stage_percent", 0),
                        last_completed_collector=getattr(progress, "last_completed_collector", ""),
                    )
                )
            except Exception:
                pass

    def _prepare_structure(self) -> None:
        for folder in [
            self.evidence_root / "applications",
            self.evidence_root / "contacts",
            self.evidence_root / "accounts",
            self.evidence_root / "call_logs",
            self.evidence_root / "sms",
            self.evidence_root / "device_information",
            self.evidence_root / "browser_artifacts",
            self.evidence_root / "whatsapp_chats",
            self.evidence_root / "whatsapp_images",
            self.evidence_root / "whatsapp_videos",
            self.evidence_root / "whatsapp_audio",
            self.evidence_root / "whatsapp_documents",
            self.evidence_root / "whatsapp_databases",
            self.evidence_root / "telegram_media",
            self.evidence_root / "telegram_images",
            self.evidence_root / "telegram_videos",
            self.evidence_root / "telegram_audio",
            self.evidence_root / "telegram_documents",
            self.evidence_root / "telegram_databases",
            self.evidence_root / "signal_media",
            self.evidence_root / "signal_images",
            self.evidence_root / "signal_videos",
            self.evidence_root / "signal_audio",
            self.evidence_root / "signal_documents",
            self.evidence_root / "signal_databases",
            self.evidence_root / "messenger_media",
            self.evidence_root / "messenger_images",
            self.evidence_root / "messenger_videos",
            self.evidence_root / "messenger_audio",
            self.evidence_root / "messenger_documents",
            self.evidence_root / "messenger_databases",
            self.evidence_root / "instagram_media",
            self.evidence_root / "instagram_images",
            self.evidence_root / "instagram_videos",
            self.evidence_root / "instagram_audio",
            self.evidence_root / "instagram_documents",
            self.evidence_root / "instagram_databases",
            self.evidence_root / "chrome_databases",
            self.evidence_root / "chrome_documents",
            self.evidence_root / "chrome_cache",
            self.evidence_root / "edge_databases",
            self.evidence_root / "edge_documents",
            self.evidence_root / "edge_cache",
            self.evidence_root / "firefox_databases",
            self.evidence_root / "firefox_documents",
            self.evidence_root / "firefox_cache",
            self.evidence_root / "brave_databases",
            self.evidence_root / "brave_documents",
            self.evidence_root / "brave_cache",
            self.evidence_root / "samsung_internet_databases",
            self.evidence_root / "samsung_internet_documents",
            self.evidence_root / "samsung_internet_cache",
            self.evidence_root / "images",
            self.evidence_root / "videos",
            self.evidence_root / "audio",
            self.evidence_root / "documents",
            self.evidence_root / "downloads",
            self.evidence_root / "timeline",
            self.evidence_root / "hashes",
            self.evidence_root / "logs",
            self.evidence_root / "connector_exports",
            self.device_root / "hashes",
            self.device_root / "logs",
            self.device_root / "custody",
            self.device_root / "reports",
            self.device_root / "exports",
            self.device_root / "inventory",
            self.device_root / "timeline",
        ]:
            folder.mkdir(parents=True, exist_ok=True)

    # -- logging / progress plumbing -------------------------------------
    #
    # Kept on the controller (rather than the collectors) so the log
    # buffer, callback firing, and acquisition.log file behave exactly as
    # before regardless of which collector produced the message.

    @safe_callback("progress_callback")
    def _emit_progress(self, percent: int, detail: Optional[str] = None) -> None:
        if self.progress_callback:
            self.progress_callback(percent, detail)

    @safe_callback("log_callback")
    def _notify_log(self, message: str) -> None:
        if self.log_callback:
            self.log_callback(message)

    def _log(self, level: str, message: str) -> str:
        entry = f"[{level}] {message}"
        self.logs.append(entry)
        if self._should_notify_ui_log(message):
            self._notify_log(entry)
        return entry

    @staticmethod
    def _should_notify_ui_log(message: str) -> bool:
        """Keep verbose ADB/discovery traces off the Qt event loop."""
        if message.startswith(("ADB START", "ADB END", "ADB ERROR", "ADB TIMEOUT")):
            return False
        if message.startswith(("DISCOVERY INVENTORY START", "DISCOVERY INVENTORY END", "DISCOVERY SKIP")):
            return False
        return True

    def _diagnostic(self, level: str, message: str, emit_progress: bool = False, percent: Optional[int] = None) -> str:
        entry = f"[{level}] {message}"
        self.logs.append(entry)
        self._write_log(message, level.lower())
        if self._should_notify_ui_log(message):
            self._notify_log(entry)
        if emit_progress and percent is not None:
            self._emit_progress(percent, message)
        return entry

    def _write_log(self, action: str, status: str) -> None:
        log_path = self.device_root / "logs" / "acquisition.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        from datetime import datetime

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"{timestamp}\t{action}\t{status}\n")

    def _write_json(self, path: Path, payload: Dict[str, Any]) -> None:
        import json

        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def _write_evidence_index(self) -> None:
        """Persist the in-memory evidence index accumulated during collection.

        ``self.evidence_index`` is the same list object shared with
        ``AcquisitionEngine``/``CollectorContext``, so it is already
        complete (and richer -- category, sha256, md5, collector,
        source_path) by the time every stage has run; no disk rescan
        needed.
        """
        self._write_json(self.device_root / "evidence_index.json", self.evidence_index)

    def _acquisition_totals_from_index(self) -> Dict[str, int]:
        """Fast totals from the in-memory index — avoids slow triple disk walks."""
        evidence_files = len(self.evidence_index)
        total_size = sum(int(item.get("size") or 0) for item in self.evidence_index)
        return {
            "files_acquired": evidence_files,
            "folders_acquired": 0,
            "evidence_files": evidence_files,
            "total_size": total_size,
        }

    # -- collector delegation ---------------------------------------------

    def extract_device_information(self) -> Dict[str, Any]:
        return self.engine.device_collector.safe_collect()

    def extract_installed_apps(self) -> Dict[str, Any]:
        return self.engine.app_collector.safe_collect()

    def extract_contacts(self) -> Dict[str, Any]:
        return self.engine.contacts_collector.safe_collect()

    def extract_media_files(self) -> Dict[str, Any]:
        return self.engine.media_collector.safe_collect()

    def extract_downloads(self) -> Dict[str, Any]:
        return self.engine.downloads_collector.safe_collect()

    def extract_documents(self) -> Dict[str, Any]:
        return self.engine.document_collector.safe_collect()

    def extract_music(self) -> Dict[str, Any]:
        return self.engine.music_collector.safe_collect()

    def extract_whatsapp_media(self) -> Dict[str, Any]:
        return self.engine.whatsapp_collector.safe_collect()

    def extract_telegram_media(self) -> Dict[str, Any]:
        return self.engine.telegram_collector.safe_collect()

    def extract_signal_media(self) -> Dict[str, Any]:
        return self.engine.signal_collector.safe_collect()

    def extract_messenger_media(self) -> Dict[str, Any]:
        return self.engine.messenger_collector.safe_collect()

    def extract_instagram_media(self) -> Dict[str, Any]:
        return self.engine.instagram_collector.safe_collect()

    def extract_browser_artifacts(self) -> Dict[str, Any]:
        return self.engine.browser_artifacts_collector.safe_collect()

    def extract_system_artifacts(self) -> Dict[str, Any]:
        return self.engine.system_artifacts_collector.safe_collect()

    def extract_full_device_storage(self) -> Dict[str, Any]:
        return self.engine.full_storage_collector.safe_collect()

    def extract_deleted_file_recovery(self) -> Dict[str, Any]:
        return self.engine.deleted_recovery_collector.safe_collect()

    def extract_file_system_inventory(self) -> Dict[str, Any]:
        return self.engine.inventory_collector.safe_collect()

    # -- full acquisition orchestration ------------------------------------

    def _stage_dispatch(self) -> Dict[str, Callable[[], Dict[str, Any]]]:
        # NOTE: maps to bound methods (self.extract_*) rather than
        # collectors directly so subclasses can override a single stage
        # (see tests/test_extraction_manager.py) without needing to touch
        # the underlying collector.
        return {
            "device_information": self.extract_device_information,
            "installed_apps": self.extract_installed_apps,
            "contacts": self.extract_contacts,
            "media_files": self.extract_media_files,
            "downloads": self.extract_downloads,
            "documents": self.extract_documents,
            "music": self.extract_music,
            "whatsapp_media": self.extract_whatsapp_media,
            "telegram_media": self.extract_telegram_media,
            "signal_media": self.extract_signal_media,
            "messenger_media": self.extract_messenger_media,
            "instagram_media": self.extract_instagram_media,
            "browser_artifacts": self.extract_browser_artifacts,
            "system_artifacts": self.extract_system_artifacts,
            "full_device_storage": self.extract_full_device_storage,
            "deleted_file_recovery": self.extract_deleted_file_recovery,
            "file_system_inventory": self.extract_file_system_inventory,
        }

    def scan_capabilities(
        self,
        investigation_type: str = DEFAULT_INVESTIGATION_TYPE,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        """Non-destructive capability scan (Phase 7.7 wizard)."""
        report = run_capability_scan(
            self.engine.run_adb,
            investigation_type=investigation_type,
            timeout=DISCOVERY_TIMEOUT,
            device_root=self.device_root,
            progress_callback=progress_callback,
        )
        write_capability_report(self.device_root, report)
        return report

    def probe_device(self) -> Dict[str, Any]:
        """Extended device detection for the acquisition wizard."""
        base = {}
        if hasattr(self.adb_manager, "get_device_info"):
            base = self.adb_manager.get_device_info()
        return probe_device_details(self.engine.run_adb, base_info=base, timeout=SHORT_TIMEOUT)

    def run_acquisition(
        self,
        profile: str = DEFAULT_PROFILE,
        custom_stages: Optional[List[str]] = None,
        resume: bool = False,
        *,
        investigation_type: Optional[str] = None,
        capability_report: Optional[Dict[str, Any]] = None,
        acquisition_queue: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Run an acquisition using a named profile (or an explicit custom stage list).

        ``profile`` is one of ``quick``/``standard``/``full_logical``/``custom``
        (see :mod:`core.acquisition.profiles`). When ``investigation_type`` is
        provided (Phase 7.7), stages are resolved from
        :mod:`core.acquisition.investigation_types` instead of ``profile``.
        """
        if investigation_type and not custom_stages:
            custom_stages = list(investigation_stages(investigation_type))
            profile = "custom"
        if not resume:
            self.logs = []
            self.evidence_index.clear()
        self._emit_progress(0, "Starting acquisition")
        self._log("INFO", "Creating evidence structure")
        self._write_log("Acquisition Started", "started")
        case_data = load_case(self.case_number)
        if case_data:
            add_custody_event(case_data["case_id"], "Acquisition Started", f"Acquisition started for device {self.device_id}")

        stage_dispatch = self._stage_dispatch()

        def stage_executor(stage_name: str) -> Dict[str, Any]:
            method = stage_dispatch.get(stage_name)
            if method is None:
                raise ValueError(f"No handler registered for acquisition stage '{stage_name}'")
            return method()

        engine_result = self.engine.run(
            stage_executor=stage_executor,
            profile=profile,
            custom_stages=custom_stages,
            resume=resume,
            telemetry_callback=self.telemetry_callback,
            pipeline_callback=self._handle_pipeline_progress,
            capability_report=capability_report,
            acquisition_queue=acquisition_queue,
            connector_callback=self._connector_collect_callback,
            investigation_type=investigation_type,
        )

        acquisition_status = "success"
        self.connector_manager.finalize_workflow(engine_result, acquisition_status)

        self._write_evidence_index()
        self._emit_progress(98, "Building acquisition summary…")
        totals = self._acquisition_totals_from_index()
        self._diagnostic("INFO", f"SUMMARY START: evidence_files={totals['evidence_files']}")
        manifest_result = engine_result.get("manifest", {})
        diagnostics_report = engine_result.get("acquisition_diagnostics") or {}
        summary = {
            "profile": engine_result.get("profile", profile),
            "files_acquired": totals["files_acquired"],
            "folders_acquired": totals["folders_acquired"],
            "evidence_files": totals["evidence_files"],
            "total_size": totals["total_size"],
            "hashes_generated": manifest_result.get("entries", 0),
            "hash_count": len(self.evidence_index),
            "discovery": engine_result.get("discovery", {}),
            "discovery_inventory": engine_result.get("discovery_inventory", {}),
            "coverage_report": engine_result.get("coverage_report", {}),
            "quality_score": engine_result.get("quality_score", {}),
            "capability_report": engine_result.get("capability_report", {}),
            "acquisition_queue": engine_result.get("acquisition_queue", {}),
            "messaging_status": engine_result.get("coverage_report", {}).get("messaging", {}),
            "integrity_verification": engine_result.get("integrity_verification", {}),
            "evidence_registered": engine_result.get("evidence_registered", 0),
            "files_failed": engine_result.get("files_failed", 0),
            "files_skipped": engine_result.get("files_skipped", 0),
            "skip_log": engine_result.get("skip_log", []),
            "stage_results": engine_result.get("results", {}),
            "acquisition_diagnostics_path": str(self.device_root / "acquisition_diagnostics.json")
            if diagnostics_report
            else None,
            "acquisition_run": engine_result.get("acquisition_run"),
            "chain_of_custody": engine_result.get("chain_of_custody", {}),
            "timeline": engine_result.get("timeline", {}),
            "connector": engine_result.get("connector", {}),
            **self.connector_manager.summary_fields(),
        }
        self._emit_progress(99, "Writing acquisition summary…")
        self._write_json(self.device_root / "acquisition_summary.json", summary)
        self._diagnostic(
            "INFO",
            f"SUMMARY END: files={totals['files_acquired']} size={totals['total_size']}",
        )

        self._log("SUCCESS", "Extraction complete")
        self._write_log("Acquisition Completed", "completed")
        case_data = load_case(self.case_number)
        if case_data:
            add_custody_event(case_data["case_id"], "Acquisition Completed", f"Acquisition completed for device {self.device_id}")
        self._emit_progress(100, "Extraction complete")
        return {
            "status": "success",
            "case_path": str(self.case_path),
            "device_root": str(self.device_root),
            "results": engine_result.get("results", {}),
            "summary": summary,
            "manifest": manifest_result,
            "logs": self.logs,
        }

    def run_full_acquisition(self) -> Dict[str, Any]:
        """Run the full 9-stage acquisition pipeline (every evidence category).

        Thin, fully backward-compatible wrapper around
        :meth:`run_acquisition` using the ``full_logical`` profile --
        identical stage order, return shape, and progress/log callback
        behavior to the original Phase 1 implementation, so
        ``ui/dashboard.py`` and ``tests/test_extraction_manager.py``
        need no changes.
        """
        return self.run_acquisition(profile="full_device", investigation_type="full_device")

    def run_intelligent_acquisition(
        self,
        investigation_type: str = DEFAULT_INVESTIGATION_TYPE,
        capability_report: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Phase 7.7: run acquisition from wizard-selected investigation type."""
        report = capability_report or self.scan_capabilities(investigation_type=investigation_type)
        from core.acquisition.acquisition_queue import build_acquisition_queue

        queue = build_acquisition_queue(report, investigation_type=investigation_type)
        return self.run_acquisition(
            investigation_type=investigation_type,
            capability_report=report,
            acquisition_queue=queue,
        )

    def run_chat_acquisition_center(
        self,
        *,
        skip_acquire: bool = False,
        skip_parser: bool = False,
    ) -> Dict[str, Any]:
        """Phase 8.1: run the dedicated WhatsApp Chat Acquisition Center pipeline."""
        from core.chat_acquisition.chat_manager import ChatAcquisitionManager

        manager = ChatAcquisitionManager(
            device_root=self.device_root,
            evidence_root=self.evidence_root,
            case_number=self.case_number,
            device_id=self.device_id,
            run_adb=self.engine.run_adb,
            db_path=self.engine.db_path,
            log=self._log,
            acquire_callback=self.extract_whatsapp_media,
        )
        return manager.run_full_pipeline(skip_acquire=skip_acquire, skip_parser=skip_parser)


def extract_device_information(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_device_information()


def extract_installed_apps(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_installed_apps()


def extract_contacts(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_contacts()


def extract_media_files(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_media_files()


def extract_downloads(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_downloads()


def extract_documents(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_documents()


def extract_music(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_music()


def extract_whatsapp_media(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_whatsapp_media()


def extract_telegram_media(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_telegram_media()


def extract_signal_media(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_signal_media()


def extract_messenger_media(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_messenger_media()


def extract_instagram_media(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_instagram_media()


def extract_file_system_inventory(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    manager = ExtractionManager(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
    return manager.extract_file_system_inventory()


def extract_device_info(adb_manager: Any, case_path: str, device_id: Optional[str] = None, case_number: Optional[str] = None) -> Dict[str, Any]:
    return extract_device_information(adb_manager=adb_manager, case_path=case_path, device_id=device_id, case_number=case_number)
