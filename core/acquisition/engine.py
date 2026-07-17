"""Wires acquisition collectors together and executes adb commands.

:class:`core.extraction_manager.ExtractionManager` is the stable public
controller; it owns case/device identity, the log buffer, and the
progress/log callbacks used by the UI, and delegates the actual
per-artifact work to the collectors instantiated here.

:meth:`AcquisitionEngine.run` is the Phase 2 orchestrator: it resolves an
acquisition profile into an ordered stage list, runs a pre-acquisition
discovery pass, executes each stage (through the ``stage_executor``
callable supplied by ``ExtractionManager`` so stage dispatch -- and any
test subclass override of an ``extract_*`` method -- keeps working),
then finalizes the run: hash manifest, evidence-database registration,
integrity verification, and a chain-of-custody artifact.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Dict, List, Optional, Set

from core.acquisition.app_collector import AppCollector
from core.acquisition.base import DEFAULT_STORAGE_ROOT, BaseCollector, CollectorContext
from core.acquisition.contacts_collector import ContactsCollector
from core.acquisition.acquisition_queue import build_acquisition_queue
from core.acquisition.collector_trace import collector_trace, write_collector_trace
from core.acquisition.adb_safety import PRODUCTION_MAX_ADB_TIMEOUT, adb_command_logger, cap_adb_timeout, run_adb_with_safety
from core.acquisition.adb_cache import ADBCache
from core.acquisition.debug_report import write_acquisition_debug_report
from core.acquisition.pipeline_audit import pipeline_audit
from core.acquisition.coverage import build_coverage_report, write_coverage_report
from core.acquisition.device_collector import DeviceCollector
from core.acquisition.discovery import discover_storage_root, run_discovery_pass
from core.acquisition.deleted_recovery_collector import DeletedRecoveryCollector
from core.acquisition.discovery_inventory import build_discovery_inventory
from core.acquisition.disk_guard import check_host_disk_space
from core.acquisition.full_storage_collector import FullStorageCollector
from core.acquisition.discovery_session import DiscoverySession
from core.acquisition.diagnostics import AcquisitionDiagnosticsCollector, write_acquisition_diagnostics
from core.acquisition.diagnostics_report import build_acquisition_diagnostics_report
from core.acquisition.document_collector import DocumentCollector
from core.acquisition.downloads_collector import DownloadsCollector
from core.acquisition.inventory_collector import InventoryCollector
from core.acquisition.media_collector import MediaCollector
from core.acquisition.music_collector import MusicCollector
from core.acquisition.pipeline import PipelineProgress, PipelineProgressCalculator
from core.acquisition.profiles import DEFAULT_PROFILE, resolve_stages
from core.acquisition.progress_engine import ProductionProgressEngine
from core.acquisition.quality_score import build_quality_score, write_quality_report
from core.acquisition.scheduler import AcquisitionScheduler
from core.acquisition.stage_pipeline import ProductionStagePipeline, StageResult
from core.acquisition.state import STATE_FILENAME, AcquisitionState, completed_relative_paths, load_previous_evidence_index
from core.acquisition.telemetry import ProgressTelemetry, TelemetryTracker
from core.acquisition.browser_artifacts_collector import BrowserArtifactsCollector
from core.acquisition.instagram_collector import InstagramCollector
from core.acquisition.messenger_collector import MessengerCollector
from core.acquisition.signal_collector import SignalCollector
from core.acquisition.system_artifacts_collector import SystemArtifactsCollector
from core.acquisition.telegram_collector import TelegramCollector
from core.acquisition.whatsapp_collector import WhatsAppCollector
from core.acquisition.weighted_progress import WeightedProgressCalculator
from core.android.acquisition_planner import AcquisitionPlanner
from core.android.compatibility_report import build_compatibility_report, write_compatibility_report
from core.android.plan_progress import PlanProgressCalculator
from core.evidence.classifier import EvidenceClassifier
from core.evidence.manager import EvidenceManager
from core.hashing.engine import HashEngine, hash_file_dual, sha256_of_file
from core.timeline.engine import TimelineEngine
from core.utils.exceptions import ADBError, ADBTimeoutError, AcquisitionError, wrap_acquisition_error
from database.case_manager import get_custody_events, get_device_record, load_case
from database.repositories.acquisition_repository import AcquisitionRepository
from core.debug.context import runtime_context
from core.debug.emergency_save import write_emergency_state
from core.debug.heartbeat import HeartbeatWorker
from core.debug.memory_monitor import memory_monitor
from core.debug.watchdog import acquisition_watchdog


class AcquisitionEngine:
    """Builds the acquisition collectors for one device and orchestrates a full run."""

    def __init__(
        self,
        adb_manager: Any,
        case_number: str,
        device_id: str,
        device_root: Path,
        evidence_root: Path,
        evidence_index: List[Dict[str, Any]],
        log: Callable[[str, str], str],
        diagnostic: Callable[..., str],
        write_log: Callable[[str, str], None],
        short_timeout: int,
        discovery_timeout: int,
        pull_timeout: int,
        db_path: Optional[str] = None,
    ) -> None:
        self.adb_manager = adb_manager
        self.case_number = case_number
        self.device_id = device_id
        self.evidence_root = evidence_root
        self.device_root = device_root
        self.evidence_index = evidence_index
        self.short_timeout = short_timeout
        self.discovery_timeout = discovery_timeout
        self.pull_timeout = pull_timeout
        self.db_path = db_path
        self._log = log
        self._diagnostic = diagnostic
        self.hash_engine = HashEngine(device_root)
        # ``db_path`` is optional and only used by tests that need an
        # isolated database instead of the shared dev/production one; the
        # UI and every pre-3.2 call site keep using the default (``None``).
        self.evidence_manager = EvidenceManager(db_path)
        self.acquisition_repository = AcquisitionRepository(db_path)
        self.timeline_engine = TimelineEngine(db_path)

        #: Per-run counters fed by the CollectorContext hooks below,
        #: surfaced on the ``acquisitions`` table row and in
        #: ``acquisition_summary.json``.
        self._files_failed = 0
        self._files_skipped = 0
        self._current_acquisition_id: Optional[int] = None
        self._skip_log: List[Dict[str, Any]] = []
        self._diagnostics_collector: Optional[AcquisitionDiagnosticsCollector] = None
        self._weighted_progress: Optional[WeightedProgressCalculator] = None
        self._pipeline_calculator = PipelineProgressCalculator()
        self._pipeline_callback: Optional[Callable[[PipelineProgress], None]] = None
        self._evidence_batch: List[Dict[str, Any]] = []
        self._evidence_batch_size = 50
        self._heartbeat_worker: Optional[HeartbeatWorker] = None
        self._adb_cache: Optional[ADBCache] = None
        self._production_progress: Optional[ProductionProgressEngine] = None
        self._plan_progress: Optional[PlanProgressCalculator] = None
        self._acquisition_plan: Optional[Any] = None

        self.context = CollectorContext(
            adb_manager=adb_manager,
            case_number=case_number,
            device_id=device_id,
            device_root=device_root,
            evidence_root=evidence_root,
            run_adb=self.run_adb,
            log=log,
            diagnostic=diagnostic,
            write_log=write_log,
            evidence_index=evidence_index,
            discovery_timeout=discovery_timeout,
            pull_timeout=pull_timeout,
            register_evidence=self._register_evidence_entry,
            report_file_failed=self._report_file_failed,
            report_file_skipped=self._report_file_skipped,
            report_artifact_skipped=self._report_artifact_skipped,
        )

        self.device_collector = DeviceCollector(self.context)
        self.app_collector = AppCollector(self.context)
        self.contacts_collector = ContactsCollector(self.context)
        self.media_collector = MediaCollector(self.context)
        self.downloads_collector = DownloadsCollector(self.context)
        self.document_collector = DocumentCollector(self.context)
        self.music_collector = MusicCollector(self.context)
        self.whatsapp_collector = WhatsAppCollector(self.context)
        self.telegram_collector = TelegramCollector(self.context)
        self.signal_collector = SignalCollector(self.context)
        self.messenger_collector = MessengerCollector(self.context)
        self.instagram_collector = InstagramCollector(self.context)
        self.browser_artifacts_collector = BrowserArtifactsCollector(self.context)
        self.system_artifacts_collector = SystemArtifactsCollector(self.context)
        self.full_storage_collector = FullStorageCollector(self.context)
        self.deleted_recovery_collector = DeletedRecoveryCollector(self.context)
        self.inventory_collector = InventoryCollector(self.context)

        self.collectors: Dict[str, BaseCollector] = {
            collector.name: collector
            for collector in (
                self.device_collector,
                self.app_collector,
                self.contacts_collector,
                self.media_collector,
                self.downloads_collector,
                self.document_collector,
                self.music_collector,
                self.whatsapp_collector,
                self.telegram_collector,
                self.signal_collector,
                self.messenger_collector,
                self.instagram_collector,
                self.browser_artifacts_collector,
                self.system_artifacts_collector,
                self.full_storage_collector,
                self.deleted_recovery_collector,
                self.inventory_collector,
            )
        }

    @staticmethod
    def _format_adb_command(command: Any) -> str:
        if isinstance(command, (list, tuple)):
            return " ".join(str(part) for part in command)
        return str(command)

    def run_adb(self, command: Any, timeout: Optional[int] = None) -> str:
        """Execute an adb command with START/END diagnostics and collector trace."""
        from core.acquisition.collector_trace import collector_trace

        command_text = self._format_adb_command(command)
        effective_timeout = cap_adb_timeout(timeout if timeout is not None else self.short_timeout)
        runtime_context.update(current_adb_command=command_text)
        collector_trace.record_adb_start(command_text)
        start = perf_counter()
        try:
            if self._adb_cache is not None:
                output = self._adb_cache.run(command, timeout=effective_timeout) or ""
            else:
                output = self._run_adb_impl(command, timeout=effective_timeout)
            collector_trace.record_adb_end(command_text, duration_seconds=perf_counter() - start)
            return output
        except Exception as exc:
            collector_trace.record_adb_end(
                command_text,
                duration_seconds=perf_counter() - start,
                exit_code=type(exc).__name__,
            )
            raise

    def _run_adb_impl(self, command: Any, timeout: Optional[int] = None) -> str:
        if not hasattr(self.adb_manager, "run_adb"):
            raise RuntimeError("adb_manager must expose a run_adb method")

        command_text = self._format_adb_command(command)
        effective_timeout = cap_adb_timeout(timeout if timeout is not None else self.short_timeout)
        runtime_context.update(current_adb_command=command_text)
        return run_adb_with_safety(
            self.adb_manager,
            command,
            timeout=effective_timeout,
            diagnostic=self._diagnostic,
            maximum_timeout=PRODUCTION_MAX_ADB_TIMEOUT,
            trace_adb=False,
        )

    # -- Phase 3.2: immediate per-file evidence-database registration ------

    def _register_evidence_entry(self, entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Persist one evidence-index entry as an ``evidence`` row immediately.

        Wired as ``CollectorContext.register_evidence`` and called by
        ``BaseCollector._append_evidence_index_entry`` right after a file
        is hashed -- the acquisition workflow is Acquire -> Hash ->
        Register -> Commit -> Continue for every artifact, not a single
        batch pass over ``evidence_index`` at the end of the run.

        ``EvidenceManager.register_file`` upserts by
        (case_number, device_uid, destination path), so calling this
        repeatedly for the same file -- including a resumed run that
        re-appends a previously acquired path -- can never create a
        duplicate row; it is always exactly one row per acquired file.
        """
        relative_path = entry.get("path")
        if not relative_path:
            return None
        absolute_path = self.device_root / relative_path
        if not absolute_path.exists():
            return None
        try:
            fields = self.evidence_manager.build_fields_from_file(
                self.case_number,
                self.device_id,
                absolute_path,
                sha256=entry.get("sha256") or entry.get("hash"),
                md5=entry.get("md5"),
                size=entry.get("size"),
                category=entry.get("category"),
                source_path=entry.get("source_path") or entry.get("source"),
                collector_name=entry.get("collector"),
                acquisition_status="acquired",
                deleted_flag=bool(entry.get("deleted_flag")) or entry.get("collector") == "deleted_file_recovery",
                recovered_flag=bool(entry.get("recovered_flag")) or entry.get("collector") == "deleted_file_recovery",
            )
            self._evidence_batch.append(fields)
            if len(self._evidence_batch) >= self._evidence_batch_size:
                self._flush_evidence_batch()
            return fields
        except Exception as exc:
            self._diagnostic("WARNING", f"Evidence registration failed for {relative_path}: {exc}")
            return None

    def _report_file_failed(self, identifier: str, reason: str) -> None:
        """Count a single file's failed pull attempt (``CollectorContext.report_file_failed``)."""
        self._files_failed += 1
        self._diagnostic("WARNING", f"File acquisition failed: {identifier} :: {reason}")

    def _report_file_skipped(self, identifier: str) -> None:
        """Count a single file skipped via resume (``CollectorContext.report_file_skipped``)."""
        self._files_skipped += 1
        self._skip_log.append({"path": identifier, "reason": "already acquired (resume)", "collector": ""})

    def _report_artifact_skipped(self, path: str, reason: str, collector: str = "") -> None:
        """Record why an artifact or folder was not acquired (Phase 7.6)."""
        self._skip_log.append({"path": path, "reason": reason, "collector": collector})
        self._diagnostic("INFO", f"SKIPPED: {path} :: {reason}")
        if self._diagnostics_collector is not None:
            self._diagnostics_collector.record(
                artifact_path=path,
                discovery_result="inaccessible",
                acquisition_attempted=False,
                success=False,
                failure_reason=reason,
                collector=collector,
            )

    def _handle_artifact_diagnostic(self, payload: Dict[str, Any]) -> None:
        if self._diagnostics_collector is None:
            return
        if payload.get("event") == "discovery":
            self._diagnostics_collector.record_discovery(
                payload.get("artifact_path", ""),
                file_count=int(payload.get("file_count") or 0),
                collector=payload.get("collector", ""),
                failure_reason=payload.get("failure_reason"),
            )
            return
        self._diagnostics_collector.record(
            artifact_path=payload.get("artifact_path", ""),
            artifact_name=payload.get("artifact_name", ""),
            discovery_result=payload.get("discovery_result", "found"),
            acquisition_attempted=bool(payload.get("acquisition_attempted")),
            success=bool(payload.get("success")),
            elapsed_seconds=float(payload.get("elapsed_seconds") or 0),
            bytes_transferred=int(payload.get("bytes_transferred") or 0),
            failure_reason=payload.get("failure_reason"),
            collector=payload.get("collector", ""),
            application=payload.get("application"),
        )

    def _emit_preparation_progress(self, message: str, *, fraction: Optional[float] = None) -> None:
        """Emit live preparation-band progress so the UI does not stall at 5%."""
        if fraction is None:
            fraction = getattr(self, "_preparation_fraction", 0.0)
        else:
            self._preparation_fraction = fraction
        self._emit_pipeline("build_inventory", message, fraction=fraction)

    def _emit_pipeline(self, phase: str, message: str, *, fraction: float = 0.0, **kwargs: Any) -> None:
        if self._pipeline_callback is None:
            return
        overall_stage = kwargs.pop("overall_stage", None)
        stage_percent = kwargs.pop("stage_percent", None)
        if self._production_progress is not None:
            self._production_progress.set_stage(phase, fraction=fraction)
            overall_stage = overall_stage or self._production_progress._current_stage
            stage_percent = stage_percent if stage_percent is not None else self._production_progress.stage_percent()
        progress = self._pipeline_calculator.build(phase, message, fraction=fraction, **kwargs)
        trace_live = collector_trace.live_snapshot()
        if self._production_progress is not None:
            progress = PipelineProgress(
                phase=progress.phase,
                percent=self._production_progress.percent(),
                message=message,
                files_done=progress.files_done,
                files_total=progress.files_total,
                bytes_done=progress.bytes_done,
                bytes_total=progress.bytes_total,
                folders_discovered=progress.folders_discovered,
                speed_bytes_per_sec=progress.speed_bytes_per_sec,
                eta_seconds=progress.eta_seconds,
                current_collector=kwargs.get("current_collector") or trace_live.get("current_collector") or progress.current_collector,
                current_file=kwargs.get("current_file") or trace_live.get("current_file") or progress.current_file,
                current_stage=kwargs.get("current_stage", progress.current_stage),
                current_application=kwargs.get("current_application", progress.current_application),
                current_artifact=kwargs.get("current_artifact") or trace_live.get("current_artifact") or progress.current_artifact,
                elapsed_seconds=kwargs.get("elapsed_seconds") or trace_live.get("elapsed_seconds") or progress.elapsed_seconds,
                stage_percent=stage_percent or 0,
                overall_stage=overall_stage or "",
                last_completed_collector=trace_live.get("last_completed_collector", ""),
            )
        try:
            self._pipeline_callback(progress)
        except Exception:
            pass

    def _emit_production_progress(self, *, stage: str, fraction: float = 0.0, message: str = "", **kwargs: Any) -> None:
        if self._production_progress is None:
            return
        self._production_progress.set_stage(stage, fraction=fraction)
        self._emit_pipeline(stage, message or stage.replace("_", " ").title(), fraction=fraction, **kwargs)

    def _flush_evidence_batch(self) -> None:
        if not self._evidence_batch:
            return
        try:
            self.evidence_manager.register_files_batch(self._evidence_batch)
        except Exception as exc:
            self._diagnostic("WARNING", f"Batch evidence registration failed: {exc}")
        finally:
            self._evidence_batch.clear()

    def _start_or_resume_acquisition_run(self, profile: str, resume: bool) -> Dict[str, Any]:
        """Create (or, on resume, reuse) the ``acquisitions`` table row for this run.

        A resumed run continues the same logical acquisition, so if the
        most recent run for this case/device is still ``running`` (i.e.
        it was interrupted rather than completed), that row is reused
        instead of starting a new one.
        """
        if resume:
            latest_run = self.acquisition_repository.latest_for_device(self.case_number, self.device_id)
            if latest_run and latest_run.get("status") == "running":
                return latest_run

        resolved_ids = self._resolve_case_and_device_ids()
        return self.acquisition_repository.record_run(
            case_number=self.case_number,
            device_uid=self.device_id,
            profile=profile,
            case_id=resolved_ids["case_id"],
            device_id=resolved_ids["device_id"],
        )

    def _update_acquisition_progress(self) -> None:
        """Push in-progress counters to the ``acquisitions`` row while a run is executing."""
        if self._current_acquisition_id is None:
            return
        try:
            self.acquisition_repository.update_status(
                self._current_acquisition_id,
                status="running",
                files_acquired=len(self.evidence_index),
                total_size=sum(item.get("size", 0) for item in self.evidence_index),
            )
        except Exception as exc:
            self._diagnostic("WARNING", f"Acquisition progress update failed: {exc}")

    def _finish_acquisition_run(self, results: Dict[str, Any], verification: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Mark the ``acquisitions`` row completed with final counts and verification results."""
        if self._current_acquisition_id is None:
            return None
        had_stage_errors = any(isinstance(result, dict) and result.get("status") == "error" for result in results.values())
        status = "completed_with_errors" if (had_stage_errors or self._files_failed > 0) else "completed"
        try:
            return self.acquisition_repository.update_status(
                self._current_acquisition_id,
                status=status,
                completed_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                files_acquired=len(self.evidence_index),
                total_size=sum(item.get("size", 0) for item in self.evidence_index),
                verified_count=verification.get("verified", 0),
                mismatched_count=len(verification.get("mismatched", [])),
                missing_count=len(verification.get("missing", [])),
            )
        except Exception as exc:
            self._diagnostic("WARNING", f"Acquisition finalize update failed: {exc}")
            return None

    def _resolve_case_and_device_ids(self) -> Dict[str, Optional[int]]:
        """Best-effort lookup of numeric case/device IDs for the ``acquisitions`` row."""
        case_row = load_case(self.case_number)
        case_id = case_row["case_id"] if case_row else None
        device_id_pk: Optional[int] = None
        if case_row:
            device_row = get_device_record(self.case_number, self.device_id)
            device_id_pk = device_row["device_id"] if device_row else None
        return {"case_id": case_id, "device_id": device_id_pk}

    # -- Phase 2 orchestration --------------------------------------------

    @staticmethod
    def _as_acquisition_error(stage: str, stage_label: str, exc: Exception) -> Exception:
        if isinstance(exc, AcquisitionError):
            return exc
        if isinstance(exc, ADBError):
            return wrap_acquisition_error(stage, stage_label, exc)
        return exc

    def _write_json(self, path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)

    def run(
        self,
        stage_executor: Callable[[str], Dict[str, Any]],
        profile: str = DEFAULT_PROFILE,
        custom_stages: Optional[List[str]] = None,
        resume: bool = False,
        telemetry_callback: Optional[Callable[[ProgressTelemetry], None]] = None,
        pipeline_callback: Optional[Callable[[PipelineProgress], None]] = None,
        capability_report: Optional[Dict[str, Any]] = None,
        acquisition_queue: Optional[Dict[str, Any]] = None,
        connector_callback: Optional[Callable[[], Dict[str, Any]]] = None,
        investigation_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run Production Acquisition Engine (Phase 8.3 staged pipeline)."""
        self._adb_cache = ADBCache(self._run_adb_impl)
        self._production_progress = ProductionProgressEngine()
        schedule = AcquisitionScheduler(investigation_type=investigation_type, profile=profile).build(
            custom_stages=custom_stages,
            capability_report=capability_report,
        )
        stages = resolve_stages(profile, custom_stages=schedule.enabled_stage_names or custom_stages)
        stage_names = [stage.name for stage in stages]

        production_pipeline = ProductionStagePipeline(
            device_root=self.device_root,
            emit_progress=lambda **kwargs: self._emit_production_progress(**kwargs),
            log=self._log,
            diagnostic=self._diagnostic,
        )
        self._write_json(self.device_root / "acquisition_schedule.json", schedule.as_dict())

        self._files_failed = 0
        self._files_skipped = 0
        self._skip_log = []
        self._pipeline_callback = pipeline_callback
        self._evidence_batch = []
        self._diagnostics_collector = AcquisitionDiagnosticsCollector(self.case_number, self.device_id)
        self.context.report_artifact_skipped = self._report_artifact_skipped
        self.context.report_artifact_diagnostic = self._handle_artifact_diagnostic
        self.context.set_progress_context = self._diagnostics_collector.set_progress_context
        self.context.emit_pipeline_message = lambda message: self._emit_preparation_progress(message)

        state_path = self.device_root / STATE_FILENAME
        resume_paths: Set[str] = set()
        if resume:
            state = AcquisitionState.load(state_path) or AcquisitionState.start_new(profile)
            previous_index = load_previous_evidence_index(self.device_root)
            if previous_index:
                self.evidence_index.extend(previous_index)
                resume_paths = completed_relative_paths(previous_index)
        else:
            state = AcquisitionState.start_new(profile)

        runtime_context.bind_acquisition(
            case_number=self.case_number,
            device_id=self.device_id,
            case_path=self.device_root.parent.parent,
            device_root=self.device_root,
            profile=profile,
        )
        acquisition_watchdog.bind(self.device_root)
        adb_command_logger.bind(self.device_root)

        def _trace_progress(snapshot: Dict[str, Any]) -> None:
            self._emit_pipeline(
                "execute_acquisition",
                f"Collecting {snapshot.get('current_collector') or 'artifacts'}",
                current_collector=snapshot.get("current_collector", ""),
                current_artifact=snapshot.get("current_artifact", ""),
                current_file=snapshot.get("current_file", ""),
                elapsed_seconds=snapshot.get("elapsed_seconds", 0),
            )

        collector_trace.bind(self.device_root, progress_callback=_trace_progress)
        pipeline_audit.bind(self.device_root)
        if self._heartbeat_worker is None:
            self._heartbeat_worker = HeartbeatWorker("acquisition-engine", device_root=self.device_root)
            self._heartbeat_worker.start()
        memory_monitor.start(device_root=self.device_root, db_path=self.db_path)

        self._current_acquisition_id = self._start_or_resume_acquisition_run(profile, resume).get("acquisition_id")
        runtime_context.update(acquisition_id=self._current_acquisition_id)

        production_pipeline.run_stage(
            "case_preparation",
            lambda: {
                "status": "success",
                "case_number": self.case_number,
                "device_root": str(self.device_root),
                "evidence_root": str(self.evidence_root),
            },
            state,
            resume=resume,
        )

        acquisition_watchdog.stage_start("Discovery", detail="Device detection and storage scan")
        self._preparation_fraction = 0.0

        self._emit_pipeline("read_device_information", "Reading device information", fraction=0.0)
        self._emit_pipeline("read_device_information", "Reading device information", fraction=0.05)
        self._preparation_fraction = 0.05

        self._emit_pipeline("verify_adb_state", "Verifying ADB state", fraction=0.0)
        try:
            adb_check = (self.run_adb(["shell", "echo", "OK"], timeout=self.short_timeout) or "").strip()
            if adb_check != "OK":
                self._report_artifact_skipped("adb shell", "adb unavailable", "engine")
        except Exception as exc:
            self._report_artifact_skipped("adb shell", f"adb unavailable: {exc}", "engine")
        self._emit_pipeline("verify_adb_state", "Verifying ADB state", fraction=0.1)
        self._preparation_fraction = 0.1

        self._emit_pipeline("discover_storage", "Discovering storage", fraction=0.0)
        android_profile = None
        storage_layout = None
        discovery_session = None
        try:
            discovery_session = DiscoverySession.build(
                self.run_adb,
                adb_cache=self._adb_cache,
                timeout=self.discovery_timeout,
            )
            android_profile = discovery_session.android_profile
            storage_layout = discovery_session.storage_layout
            storage_root = discovery_session.storage_root
            self.context.android_profile = android_profile
            self.context.storage_layout = storage_layout
            self.context.path_probe = discovery_session.path_probe
        except Exception as exc:
            try:
                storage_root = discover_storage_root(
                    self.run_adb,
                    timeout=self.discovery_timeout,
                    android_profile=android_profile,
                    storage_layout=storage_layout,
                )
            except Exception:
                storage_root = DEFAULT_STORAGE_ROOT
            self._diagnostic("WARNING", f"Universal storage discovery failed, using fallback {storage_root}: {exc}")
        self.context.storage_root = storage_root
        self.context.resume_completed_paths = resume_paths
        self._diagnostic("INFO", f"Storage root resolved: {storage_root}")
        if android_profile is not None:
            self._diagnostic(
                "INFO",
                f"Android profile: {android_profile.manufacturer} {android_profile.model} "
                f"API {android_profile.sdk} ({android_profile.manufacturer_key})",
            )
        self._emit_pipeline("discover_storage", f"Storage root: {storage_root}", fraction=0.2)
        self._preparation_fraction = 0.2

        def _device_validation() -> Dict[str, Any]:
            from core.acquisition.device_probe import probe_device_details

            details = probe_device_details(self.run_adb, timeout=self.short_timeout)
            if discovery_session is not None:
                details.setdefault("installed_packages", len(discovery_session.installed_packages))
            elif self._adb_cache is not None:
                self._adb_cache.load_installed_packages(timeout=self.short_timeout)
                self._adb_cache.snapshot.android_version = str(details.get("android_version", ""))
                self._adb_cache.snapshot.api_level = str(details.get("api_level", ""))
                self._adb_cache.snapshot.root_status = str(details.get("root_status", ""))
                self._adb_cache.snapshot.storage_root = storage_root
            return {"status": "success", "details": details}

        production_pipeline.run_stage("device_validation", _device_validation, state, resume=resume)

        if capability_report:
            self._write_json(self.device_root / "capability_report.json", capability_report)
            if capability_report.get("storage_inventory"):
                discovery_inventory = capability_report.get("storage_inventory") or {}
            else:
                discovery_inventory = production_pipeline.lightweight_inventory_from_capability(capability_report)
        else:
            discovery_inventory = None

        if discovery_inventory is None:
            self._emit_pipeline("build_inventory", "Building discovery inventory", fraction=0.25)
            self._preparation_fraction = 0.25

            def _inventory_progress(snapshot: Dict[str, Any]) -> None:
                paths_total = max(snapshot.get("paths_total") or 1, 1)
                base = 0.25
                span = 0.25
                fraction = base + span * ((snapshot.get("paths_scanned") or 0) / paths_total)
                self._preparation_fraction = fraction
                self._emit_pipeline(
                    "build_inventory",
                    f"Inventory: scanning {snapshot.get('current_path', '')}",
                    fraction=fraction,
                    files_total=snapshot.get("total_files") or 0,
                    bytes_total=snapshot.get("total_bytes") or 0,
                    folders_discovered=snapshot.get("paths_scanned") or 0,
                )

            discovery_inventory = build_discovery_inventory(
                self.run_adb,
                storage_root,
                timeout=self.discovery_timeout,
                storage_layout=storage_layout,
                progress_callback=_inventory_progress,
                path_probe=self.context.path_probe,
            )

        self._write_json(self.device_root / "discovery_inventory.json", discovery_inventory)
        discovered_files_total = int(discovery_inventory.get("total_estimated_files") or 0)
        discovered_bytes_total = int(discovery_inventory.get("total_estimated_bytes") or 0)

        disk_report = check_host_disk_space(self.device_root, discovery_inventory)
        self._write_json(self.device_root / "disk_space_report.json", disk_report.as_dict())
        self._diagnostic("INFO" if disk_report.ok else "WARNING", disk_report.message)
        if not disk_report.ok:
            self._log("WARNING", disk_report.message)

        queue_payload = acquisition_queue or build_acquisition_queue(
            capability_report or {"total_estimated_files": discovered_files_total, "total_estimated_bytes": discovered_bytes_total},
            discovery_inventory=discovery_inventory,
        )
        self._write_json(self.device_root / "acquisition_queue.json", queue_payload)
        self._emit_pipeline(
            "build_inventory",
            f"Queue: {queue_payload.get('stage_count', 0)} stages, {queue_payload.get('total_estimated_files', 0)} files",
            fraction=1.0,
            files_total=queue_payload.get("total_estimated_files") or discovered_files_total,
            bytes_total=queue_payload.get("total_estimated_bytes") or discovered_bytes_total,
        )

        def _discovery_progress(stage_name: str, message: str, fraction: float) -> None:
            prep_fraction = 0.5 + (0.45 * fraction)
            self._preparation_fraction = prep_fraction
            self._emit_pipeline(
                "build_inventory",
                message,
                fraction=prep_fraction,
                current_collector=stage_name,
                current_application=message.replace("Discovering ", ""),
            )

        discovery_summary = run_discovery_pass(
            self.context,
            self.collectors,
            stage_names,
            progress_callback=_discovery_progress,
        )
        self._write_json(self.device_root / "discovery_summary.json", discovery_summary)
        self._weighted_progress = WeightedProgressCalculator(discovery_summary)

        if android_profile is None or storage_layout is None:
            from core.android.android_profile import AndroidProfile
            from core.android.storage_profiles import StorageLayout

            android_profile = AndroidProfile(
                manufacturer=str((capability_report or {}).get("manufacturer", "Unknown")),
                model="Unknown",
                sdk=int((capability_report or {}).get("api_level") or 0),
                adb_capabilities={"shell": True, "packages": True, "storage": True, "pull": True},
            )
            storage_layout = StorageLayout(primary_root=storage_root)

        skipped_from_capability = list((capability_report or {}).get("skipped_stages") or [])
        planner = AcquisitionPlanner(
            android_profile,
            storage_layout,
            capability_report=capability_report,
            discovery_inventory=discovery_inventory,
            discovery_summary=discovery_summary,
            enabled_stages=stage_names,
            skipped_stages=skipped_from_capability,
        )

        self._acquisition_plan = planner.build()
        self._write_json(self.device_root / "acquisition_plan.json", self._acquisition_plan.as_dict())
        compat_payload = build_compatibility_report(
            android_profile,
            storage_layout,
            plan=self._acquisition_plan,
            enabled_stages=stage_names,
        )
        write_compatibility_report(self.device_root, compat_payload)
        self._plan_progress = PlanProgressCalculator(self._acquisition_plan)
        if not discovered_files_total:
            discovered_files_total = sum(item["file_count"] for item in discovery_summary.values())
        if not discovered_bytes_total:
            discovered_bytes_total = sum(item["estimated_size_bytes"] for item in discovery_summary.values())

        self._emit_pipeline(
            "build_inventory",
            f"Inventory: {discovered_files_total} files, {discovered_bytes_total} bytes estimated",
            fraction=0.98,
            files_total=discovered_files_total,
            bytes_total=discovered_bytes_total,
            folders_discovered=len(discovery_inventory.get("entries") or []),
        )
        self._preparation_fraction = 0.98
        self._log("INFO", f"Discovery complete: {discovered_files_total} files (~{discovered_bytes_total} bytes)")
        acquisition_watchdog.stage_end("Discovery", detail=f"{discovered_files_total} files")
        acquisition_watchdog.stage_start("Inventory", detail="Discovery inventory complete")
        acquisition_watchdog.stage_end("Inventory")
        acquisition_watchdog.stage_start("Queue", detail=f"{queue_payload.get('stage_count', 0)} stages")
        acquisition_watchdog.stage_end("Queue")

        def _telemetry_bridge(telemetry: ProgressTelemetry) -> None:
            if self._plan_progress is not None:
                pipeline_percent = self._plan_progress.update(
                    files_done=telemetry.files_done,
                    bytes_done=telemetry.bytes_done,
                )
                stage_percent = self._plan_progress.stage_percent()
            elif self._weighted_progress is not None:
                runtime_context.update(progress_percent=self._weighted_progress.percent())
                stage_files_done = getattr(telemetry, "stage_files_done", 0) or telemetry.files_done
                stage_files_total = getattr(telemetry, "stage_files_total", 0) or telemetry.files_total
                intra = self._weighted_progress.update_intra_stage(
                    files_done=stage_files_done,
                    files_total=stage_files_total,
                    bytes_done=telemetry.bytes_done,
                    bytes_total=telemetry.bytes_total,
                )
                pipeline_percent = self._weighted_progress.percent()
                stage_percent = int(intra * 100)
            else:
                pipeline_percent = self._pipeline_calculator.phase_percent(
                    "execute_acquisition",
                    (telemetry.bytes_done / telemetry.bytes_total) if telemetry.bytes_total else (
                        (telemetry.files_done / telemetry.files_total) if telemetry.files_total else 0.0
                    ),
                )
                stage_percent = pipeline_percent
            runtime_context.update(
                progress_percent=pipeline_percent,
                current_collector=telemetry.collector or "",
                current_application=telemetry.current_application or telemetry.collector or "",
                current_artifact=telemetry.current_artifact or "",
                current_file=telemetry.current_file or "",
                bytes_transferred=telemetry.bytes_done,
            )
            collector_trace.touch_activity(
                artifact=telemetry.current_artifact or "",
                file_path=telemetry.current_file or "",
            )
            if self._heartbeat_worker is not None:
                self._heartbeat_worker.touch(last_file=telemetry.current_file or "", activity=telemetry.message)
            telemetry_tracker.set_pipeline_percent(pipeline_percent)
            self._emit_pipeline(
                "execute_acquisition",
                telemetry.message,
                files_done=telemetry.files_done,
                files_total=telemetry.files_total,
                bytes_done=telemetry.bytes_done,
                bytes_total=telemetry.bytes_total,
                speed_bytes_per_sec=telemetry.speed_bytes_per_sec,
                eta_seconds=telemetry.eta_seconds,
                current_collector=telemetry.collector,
                current_file=telemetry.current_file,
                current_stage=telemetry.current_stage or telemetry.collector,
                current_application=telemetry.current_application or telemetry.collector,
                current_artifact=telemetry.current_artifact,
                elapsed_seconds=telemetry.elapsed_seconds,
            )
            if telemetry_callback:
                bridged = ProgressTelemetry(
                    stage_number=telemetry.stage_number,
                    stage_count=telemetry.stage_count,
                    collector=telemetry.collector,
                    files_done=telemetry.files_done,
                    files_total=telemetry.files_total,
                    bytes_done=telemetry.bytes_done,
                    bytes_total=telemetry.bytes_total,
                    speed_bytes_per_sec=telemetry.speed_bytes_per_sec,
                    eta_seconds=telemetry.eta_seconds,
                    percent=pipeline_percent,
                    message=telemetry.message,
                    phase="execute_acquisition",
                    current_file=telemetry.current_file,
                    folders_discovered=len(discovery_inventory.get("entries") or []),
                    current_stage=telemetry.current_stage or telemetry.collector,
                    current_application=telemetry.current_application or telemetry.collector,
                    current_artifact=telemetry.current_artifact,
                    elapsed_seconds=telemetry.elapsed_seconds,
                    transferred_files=telemetry.files_done,
                    stage_files_done=getattr(telemetry, "stage_files_done", 0),
                    stage_files_total=getattr(telemetry, "stage_files_total", 0),
                )
                try:
                    telemetry_callback(bridged)
                except Exception:
                    pass

        telemetry_tracker = TelemetryTracker(
            stage_count=len(stage_names),
            telemetry_callback=_telemetry_bridge,
            min_interval_seconds=0.45,
        )
        telemetry_tracker.set_totals(files_total=discovered_files_total, bytes_total=discovered_bytes_total)
        telemetry_tracker.folders_discovered = len(discovery_inventory.get("entries") or [])
        self.context.report_file_progress = telemetry_tracker.report_file
        self.context.set_stage_files_total = telemetry_tracker.set_stage_files_total

        connector_result: Optional[Dict[str, Any]] = None
        connector_holder: Dict[str, Any] = {}

        def _connector_handler() -> Dict[str, Any]:
            acquisition_watchdog.stage_start("Connector Acquisition", detail="Forensic connector export")
            self._log("INFO", "Starting connector acquisition phase")
            try:
                result = connector_callback() if connector_callback else {"status": "skipped"}
                connector_holder["result"] = result
                status = result.get("status") if isinstance(result, dict) else "unknown"
                self._diagnostic("INFO", f"Connector acquisition status={status}")
                acquisition_watchdog.stage_end(
                    "Connector Acquisition",
                    detail=str(status),
                    status="success" if status in {"success", "partial", "skipped"} else "error",
                )
                return result if isinstance(result, dict) else {"status": "success"}
            except Exception as exc:
                result = {"status": "error", "error": str(exc)}
                connector_holder["result"] = result
                self._diagnostic("WARNING", f"Connector acquisition failed: {exc}")
                self._log("INFO", "Continuing acquisition after connector failure")
                acquisition_watchdog.stage_end("Connector Acquisition", detail="error", status="error")
                return result

        if connector_callback is not None:
            production_pipeline.run_stage("connector", _connector_handler, state, resume=resume)
            connector_result = connector_holder.get("result")

        self.context.emit_pipeline_message = None
        self.context.emit_acquisition_message = lambda message, label="": self._emit_pipeline(
            "execute_acquisition",
            message,
            current_application=label or message.replace("Collecting ", ""),
        )

        results: Dict[str, Any] = {}
        try:
            for index, stage in enumerate(stages, start=1):
                if resume and state.is_stage_complete(stage.name):
                    self._diagnostic("INFO", f"RESUME SKIP STAGE (already completed): {stage.label}")
                    results[stage.name] = {"status": "success", "resumed": True}
                    continue

                telemetry_tracker.begin_stage(index, stage.label, application=stage.label)
                if self._diagnostics_collector is not None:
                    self._diagnostics_collector.begin_stage(stage.name, stage.label)
                if self._weighted_progress is not None:
                    self._weighted_progress.begin_stage(stage.name)
                runtime_context.update(
                    current_stage=stage.label,
                    current_collector=stage.name,
                    current_application=stage.label,
                    queue_length=max(len(stages) - index, 0),
                    evidence_count=len(self.evidence_index),
                    bytes_transferred=sum(int(item.get("size", 0)) for item in self.evidence_index),
                )
                write_emergency_state(
                    state,
                    state_path,
                    current_stage=stage.label,
                    current_collector=stage.name,
                    evidence_count=len(self.evidence_index),
                    bytes_transferred=sum(int(item.get("size", 0)) for item in self.evidence_index),
                    completed_stages=list(runtime_context.context.completed_stages),
                    queue_length=max(len(stages) - index + 1, 0),
                )
                state.mark_stage(stage.name, "running")
                state.save(state_path)
                acquisition_watchdog.stage_start("Acquisition", detail=stage.label)

                stage_start = perf_counter()
                self._log("INFO", f"Starting {stage.label}")
                self._emit_pipeline(
                    "execute_acquisition",
                    f"Collecting {stage.label}",
                    current_collector=stage.label,
                    current_application=stage.label,
                    files_done=telemetry_tracker.files_done,
                    files_total=telemetry_tracker.files_total,
                    bytes_done=telemetry_tracker.bytes_done,
                    bytes_total=telemetry_tracker.bytes_total,
                )
                try:
                    result = stage_executor(stage.name)
                except Exception as exc:
                    elapsed = perf_counter() - stage_start
                    acquisition_error = self._as_acquisition_error(stage.name, stage.label, exc)
                    self._diagnostic("ERROR", f"STAGE ERROR after {elapsed:.2f}s: {stage.label} :: {acquisition_error}")
                    self._report_artifact_skipped(stage.name, str(acquisition_error), stage.name)
                    self._log("INFO", f"Continuing acquisition after {stage.label} failure")
                    results[stage.name] = {"status": "error", "error": str(acquisition_error), "collector_failed": True}
                    state.mark_stage(stage.name, "error")
                    acquisition_watchdog.stage_end("Acquisition", detail=f"{stage.label} error", status="error")
                    if self._diagnostics_collector is not None:
                        self._diagnostics_collector.end_stage(stage.name, results[stage.name])
                    if self._weighted_progress is not None:
                        self._weighted_progress.complete_stage(stage.name)
                else:
                    results[stage.name] = result
                    elapsed = perf_counter() - stage_start
                    stage_status = result.get("status", "unknown") if isinstance(result, dict) else "unknown"
                    self._diagnostic("INFO", f"STAGE END after {elapsed:.2f}s: {stage.label} status={stage_status}")
                    state.mark_stage(stage.name, "success" if stage_status == "success" else "error")
                    acquisition_watchdog.stage_end(
                        "Acquisition",
                        detail=f"{stage.label} {stage_status}",
                        status="success" if stage_status == "success" else "error",
                    )
                    if self._diagnostics_collector is not None:
                        self._diagnostics_collector.end_stage(stage.name, results[stage.name])
                    if self._weighted_progress is not None:
                        self._weighted_progress.complete_stage(stage.name)
                state.save(state_path)
                self._update_acquisition_progress()
            production_pipeline.mark_complete(
                "adb_acquisition",
                StageResult(name="adb_acquisition", status="success", payload={"collectors": len(results)}),
                state,
            )
        finally:
            self._flush_evidence_batch()
            telemetry_tracker.finish()
            self.context.report_file_progress = None
            if self._heartbeat_worker is not None:
                self._heartbeat_worker.stop()
            memory_monitor.stop()

        acquisition_watchdog.stage_start("Hashing", detail="Integrity verification")
        def _verify_progress(done: int, total: int) -> None:
            fraction = done / total if total else 1.0
            runtime_context.update(current_stage="Hashing", progress_percent=fraction * 100)
            self._emit_pipeline("verify_hashes", f"Hashing: {done} / {total}", fraction=fraction, files_done=done, files_total=total)

        finalize_result = self._finalize(verify_progress_callback=_verify_progress)
        acquisition_watchdog.stage_end("Hashing")
        acquisition_watchdog.stage_start("Evidence Registration", detail="Finalize acquisition run")
        acquisition_run = self._finish_acquisition_run(results, finalize_result.get("integrity_verification", {}))
        acquisition_watchdog.stage_end("Evidence Registration")

        if investigation_type == "chat_investigation":
            from core.acquisition.workflow.chat_investigation_workflow import run_chat_investigation_workflow

            acquisition_watchdog.stage_start("Parser", detail="Chat investigation workflow")
            self._emit_pipeline("parser", "Chat investigation workflow", fraction=0.0)
            workflow_start = perf_counter()
            workflow_result = run_chat_investigation_workflow(
                self,
                emit_pipeline=lambda stage, msg, fraction=0.0, **kw: self._emit_pipeline(
                    stage, msg, fraction=fraction, **kw
                ),
            )
            if self._diagnostics_collector is not None:
                self._diagnostics_collector.stage_timings["chat_investigation_workflow"] = round(
                    perf_counter() - workflow_start, 3
                )
            acquisition_watchdog.stage_end("Parser")

            chat_source_intelligence = workflow_result.get("chat_source_intelligence", {})
            messaging_result = workflow_result.get("messaging", {})
            browser_result = workflow_result.get("browser", {})
            system_result = workflow_result.get("system", {})
            timeline_result = workflow_result.get("timeline", {})
            trail_result = workflow_result.get("trails", {})

            timeline_events = int(timeline_result.get("new_events") or 0)
            runtime_context.update(timeline_status="complete")
            self._emit_pipeline(
                "build_timeline",
                f"Timeline: {timeline_events} events",
                fraction=1.0,
                files_done=timeline_events,
                files_total=max(timeline_events, 1),
            )
            trails_total = int(trail_result.get("trails_total") or trail_result.get("trails_created") or 0)
            runtime_context.update(trail_status="complete")
            self._emit_pipeline(
                "build_trails",
                f"Trail reconstruction: {trails_total} trails",
                fraction=1.0,
                files_done=trails_total,
                files_total=max(trails_total, 1),
            )
        else:
            runtime_context.update(timeline_status="running")
            acquisition_watchdog.stage_start("Timeline", detail="Building timeline")
            self._emit_pipeline("build_timeline", "Building timeline", fraction=0.0)
            timeline_start = perf_counter()
            timeline_result = self._build_timeline_after_acquisition()
            timeline_elapsed = perf_counter() - timeline_start
            timeline_result["elapsed_seconds"] = round(timeline_elapsed, 3)
            if self._diagnostics_collector is not None:
                self._diagnostics_collector.stage_timings["build_timeline"] = round(timeline_elapsed, 3)
            timeline_events = int(timeline_result.get("new_events") or 0)
            runtime_context.update(timeline_status="complete")
            acquisition_watchdog.stage_end("Timeline", detail=f"{timeline_events} events")
            self._emit_pipeline(
                "build_timeline",
                f"Timeline: {timeline_events} events",
                fraction=1.0,
                files_done=timeline_events,
                files_total=max(timeline_events, 1),
            )

            chat_source_intelligence = self._run_chat_source_intelligence()
            self._emit_pipeline("parser", "Parsing messaging artifacts", fraction=0.0)
            messaging_result = self._parse_messaging_after_acquisition()
            browser_result = self._parse_browser_after_acquisition()
            system_result = self._parse_system_after_acquisition()
            self._emit_pipeline("parser", "Parser stage complete", fraction=1.0)

            runtime_context.update(trail_status="running")
            acquisition_watchdog.stage_start("Trail", detail="Trail reconstruction")
            self._emit_pipeline("build_trails", "Trail reconstruction", fraction=0.0)
            trail_start = perf_counter()
            trail_result = self._build_trails_after_acquisition()
            trail_elapsed = perf_counter() - trail_start
            trail_result["elapsed_seconds"] = round(trail_elapsed, 3)
            if self._diagnostics_collector is not None:
                self._diagnostics_collector.stage_timings["build_trails"] = round(trail_elapsed, 3)
            trails_total = int(trail_result.get("trails_total") or trail_result.get("trails_created") or 0)
            runtime_context.update(trail_status="complete")
            acquisition_watchdog.stage_end("Trail", detail=f"{trails_total} trails")
            self._emit_pipeline(
                "build_trails",
                f"Trail reconstruction: {trails_total} trails",
                fraction=1.0,
                files_done=trails_total,
                files_total=max(trails_total, 1),
            )

        coverage_report = build_coverage_report(
            case_number=self.case_number,
            device_uid=self.device_id,
            stage_results=results,
            evidence_index=self.evidence_index,
            messaging_result=messaging_result,
            browser_result=browser_result,
            system_result=system_result,
            discovery_inventory=discovery_inventory,
            skip_log=self._skip_log,
        )
        write_coverage_report(self.device_root, coverage_report)

        quality_report = build_quality_score(
            coverage_report=coverage_report,
            capability_report=capability_report,
            integrity_verification=finalize_result.get("integrity_verification"),
            files_failed=self._files_failed,
            skip_log=self._skip_log,
        )
        write_quality_report(self.device_root, quality_report)

        diagnostics_report = None
        if self._diagnostics_collector is not None:
            diagnostics_report = build_acquisition_diagnostics_report(
                self._diagnostics_collector,
                evidence_index=self.evidence_index,
                skip_log=self._skip_log,
                capability_report=capability_report,
                coverage_report=coverage_report,
                messaging_result=messaging_result,
                timeline_result=timeline_result,
                trail_result=trail_result,
                integrity_verification=finalize_result.get("integrity_verification"),
                evidence_registered=len(self.evidence_index),
                total_bytes=sum(item.get("size", 0) for item in self.evidence_index),
                db_path=self.db_path,
            )
            write_acquisition_diagnostics(self.device_root, diagnostics_report)

        self._emit_pipeline("finalize_case", "Finalizing case", fraction=1.0)

        debug_report_path = None
        collector_trace_path = None
        try:
            runtime_context.update(evidence_count=len(self.evidence_index))
            collector_trace_path = str(write_collector_trace(self.device_root))
            debug_report_path = str(write_acquisition_debug_report(self.device_root))
        except Exception:
            pass

        return {
            "results": results,
            "profile": profile,
            "stages": stage_names,
            "discovery": discovery_summary,
            "discovery_inventory": discovery_inventory,
            "acquisition_queue": queue_payload,
            "capability_report": capability_report,
            "coverage_report": coverage_report,
            "quality_score": quality_report,
            "skip_log": self._skip_log,
            "files_failed": self._files_failed,
            "files_skipped": self._files_skipped,
            "acquisition_diagnostics": diagnostics_report,
            "acquisition_run": acquisition_run,
            "timeline": timeline_result,
            "chat_source_intelligence": chat_source_intelligence,
            "messaging": messaging_result,
            "browser": browser_result,
            "system": system_result,
            "trails": trail_result,
            "connector": connector_result,
            "production_pipeline": production_pipeline.summary(),
            "acquisition_schedule": schedule.as_dict(),
            "acquisition_debug_report": debug_report_path,
            "collector_trace": collector_trace_path,
            **finalize_result,
        }

    def _build_timeline_after_acquisition(self) -> Dict[str, Any]:
        """Extend this device's timeline (Phase 4.2) now that every evidence row is committed.

        Runs after ``_finish_acquisition_run`` so the newly-completed
        ``acquisitions`` row (with its ``completed_at``/``status``) is
        already visible to ``AcquisitionLifecycleEventsSource``, and every
        file acquired this run has already been registered/verified in
        the evidence table. This is a best-effort, additive step: a
        Timeline Engine failure must never be reported as an acquisition
        failure, since the acquisition itself already succeeded.
        """
        try:
            return self.timeline_engine.build_timeline(self.case_number, self.device_id)
        except Exception as exc:
            self._diagnostic("WARNING", f"Timeline build failed after acquisition: {exc}")
            return {"case_number": self.case_number, "device_uid": self.device_id, "new_events": 0, "error": str(exc)}

    def _run_chat_source_intelligence(self) -> Dict[str, Any]:
        """Phase 8.1.5: analyze messaging sources before any parser executes."""
        acquisition_watchdog.stage_start("Chat Source Intelligence")
        self._emit_pipeline("parser", "Analyzing chat sources…", fraction=0.0)
        try:
            from core.chat_intelligence.chat_source_engine import ChatSourceEngine

            intel_engine = ChatSourceEngine(
                device_root=self.device_root,
                evidence_root=self.evidence_root,
                case_number=self.case_number,
                device_id=self.device_id,
                run_adb=self.run_adb,
                log=self._log,
            )
            report = intel_engine.analyze(write_report=True)
            self._diagnostic("INFO", f"Chat source intelligence report: {intel_engine.report_path}")
            return {"status": "success", "report_path": str(intel_engine.report_path), "applications": list((report.get("applications") or {}).keys())}
        except Exception as exc:
            self._diagnostic("WARNING", f"Chat source intelligence failed: {exc}")
            return {"status": "error", "error": str(exc)}
        finally:
            acquisition_watchdog.stage_end("Chat Source Intelligence")

    def _emit_parser_progress(self, domain: str, parser_key: str, index: int, total: int) -> None:
        fraction = 1.0 if total <= 0 else (index + 0.5) / total
        self._emit_pipeline(
            "parser",
            f"Parsing {domain}/{parser_key}…",
            fraction=fraction,
            current_application=domain,
            current_artifact=parser_key,
        )

    def _parse_messaging_after_acquisition(self) -> Dict[str, Any]:
        """Parse acquired messaging artifacts (Phase 5.2+) via :class:`MessagingEngine`."""
        acquisition_watchdog.stage_start("Messaging Parser")
        runtime_context.update(parser_executing="messaging")
        try:
            from core.messaging.bootstrap import create_messaging_engine
            from core.messaging.parser_base import ParserContext

            engine = create_messaging_engine(self.db_path)
            context = ParserContext(
                case_number=self.case_number,
                device_uid=self.device_id,
                evidence_root=str(self.evidence_root),
            )
            results: Dict[str, Any] = {}
            parsers = list(engine.list_registered_parsers())
            total = len(parsers)
            for index, parser in enumerate(parsers):
                self._emit_parser_progress("messaging", parser.app_key, index, total)
                runtime_context.update(parser_executing=f"messaging:{parser.app_key}")
                self._diagnostic("INFO", f"PARSER START: messaging/{parser.app_key}")
                try:
                    results[parser.app_key] = engine.execute_parser(parser.app_key, context, publish_timeline=True)
                    self._diagnostic("INFO", f"PARSER END: messaging/{parser.app_key} status=success")
                except KeyError:
                    results[parser.app_key] = {
                        "app_key": parser.app_key,
                        "sources_processed": 0,
                        "new_messages": 0,
                        "timeline_events": 0,
                    }
                except Exception as exc:
                    self._diagnostic("WARNING", f"{parser.display_name} messaging parse failed after acquisition: {exc}")
                    self._diagnostic("INFO", f"PARSER END: messaging/{parser.app_key} status=error")
                    results[parser.app_key] = {
                        "app_key": parser.app_key,
                        "sources_processed": 0,
                        "new_messages": 0,
                        "timeline_events": 0,
                        "error": str(exc),
                    }
            return results
        except Exception as exc:
            self._diagnostic("WARNING", f"Messaging parse failed after acquisition: {exc}")
            return {"error": str(exc)}
        finally:
            runtime_context.update(parser_executing="")
            acquisition_watchdog.stage_end("Messaging Parser")

    def _parse_browser_after_acquisition(self) -> Dict[str, Any]:
        """Parse acquired browser artifacts (Phase 7.1) via :class:`BrowserEngine`."""
        acquisition_watchdog.stage_start("Browser Parser")
        runtime_context.update(parser_executing="browser")
        try:
            from core.browser.bootstrap import create_browser_engine
            from core.browser.parser_base import ParserContext

            engine = create_browser_engine(self.db_path)
            context = ParserContext(
                case_number=self.case_number,
                device_uid=self.device_id,
                evidence_root=str(self.evidence_root),
            )
            results: Dict[str, Any] = {}
            parsers = list(engine.list_registered_parsers())
            total = len(parsers)
            for index, parser in enumerate(parsers):
                self._emit_parser_progress("browser", parser.app_key, index, total)
                runtime_context.update(parser_executing=f"browser:{parser.app_key}")
                self._diagnostic("INFO", f"PARSER START: browser/{parser.app_key}")
                try:
                    results[parser.app_key] = engine.execute_parser(parser.app_key, context, publish_timeline=True)
                    self._diagnostic("INFO", f"PARSER END: browser/{parser.app_key} status=success")
                except Exception as exc:
                    self._diagnostic("WARNING", f"{parser.display_name} browser parse failed after acquisition: {exc}")
                    self._diagnostic("INFO", f"PARSER END: browser/{parser.app_key} status=error")
                    results[parser.app_key] = {
                        "app_key": parser.app_key,
                        "sources_processed": 0,
                        "new_artifacts": 0,
                        "timeline_events": 0,
                        "error": str(exc),
                    }
            return results
        except Exception as exc:
            self._diagnostic("WARNING", f"Browser parse failed after acquisition: {exc}")
            return {"error": str(exc)}
        finally:
            runtime_context.update(parser_executing="")
            acquisition_watchdog.stage_end("Browser Parser")

    def _parse_system_after_acquisition(self) -> Dict[str, Any]:
        """Parse acquired system artifacts (Phase 7.3.2+) via :class:`SystemEngine`.

        Mirrors :meth:`_parse_messaging_after_acquisition`/
        :meth:`_parse_browser_after_acquisition`: best-effort and additive
        -- a System Framework failure is logged as a diagnostic warning
        and never masks an otherwise-successful acquisition.
        """
        acquisition_watchdog.stage_start("System Parser")
        runtime_context.update(parser_executing="system")
        try:
            from core.system.bootstrap import create_system_engine
            from core.system.parser_base import ParserContext

            engine = create_system_engine(self.db_path)
            context = ParserContext(
                case_number=self.case_number,
                device_uid=self.device_id,
                evidence_root=str(self.evidence_root),
            )
            results: Dict[str, Any] = {}
            parsers = list(engine.list_registered_parsers())
            total = len(parsers)
            for index, parser in enumerate(parsers):
                self._emit_parser_progress("system", parser.source_key, index, total)
                runtime_context.update(parser_executing=f"system:{parser.source_key}")
                self._diagnostic("INFO", f"PARSER START: system/{parser.source_key}")
                try:
                    results[parser.source_key] = engine.execute_parser(parser.source_key, context, publish_timeline=True)
                    self._diagnostic("INFO", f"PARSER END: system/{parser.source_key} status=success")
                except Exception as exc:
                    self._diagnostic("WARNING", f"{parser.display_name} system parse failed after acquisition: {exc}")
                    self._diagnostic("INFO", f"PARSER END: system/{parser.source_key} status=error")
                    results[parser.source_key] = {
                        "source_key": parser.source_key,
                        "sources_processed": 0,
                        "new_artifacts": 0,
                        "timeline_events": 0,
                        "error": str(exc),
                    }
            return results
        except Exception as exc:
            self._diagnostic("WARNING", f"System artifact parse failed after acquisition: {exc}")
            return {"error": str(exc)}
        finally:
            runtime_context.update(parser_executing="")
            acquisition_watchdog.stage_end("System Parser")

    def _build_trails_after_acquisition(self) -> Dict[str, Any]:
        """Build forensic trails (Phase 7.5/7.6) after timeline and parsers complete."""
        try:
            from core.trail.bootstrap import create_trail_engine

            engine = create_trail_engine(self.db_path)
            return engine.build_trails(self.case_number, self.device_id)
        except Exception as exc:
            self._diagnostic("WARNING", f"Trail build failed after acquisition: {exc}")
            return {"case_number": self.case_number, "device_uid": self.device_id, "trails_created": 0, "error": str(exc)}

    def _finalize(self, verify_progress_callback: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
        """Post-stage steps common to every profile: manifest, registration, verification, custody."""
        self._emit_pipeline("verify_hashes", "Generating hash manifest", fraction=0.0)
        manifest_start = perf_counter()
        manifest_result = self.generate_hash_manifest(
            case_number=self.case_number,
            device_id=self.device_id,
            manifest_path=self.device_root / "hashes" / "manifest.json",
        )
        self._write_top_level_hash_manifest(manifest_result)
        self._diagnostic(
            "INFO",
            f"Hash manifest after {perf_counter() - manifest_start:.2f}s entries={manifest_result.get('entries', 0)}",
        )

        registered_count = self.evidence_manager.get_evidence_count(self.case_number, self.device_id)
        verification = self._verify_integrity(progress_callback=verify_progress_callback)
        custody = self._write_chain_of_custody()
        self._emit_pipeline("verify_hashes", "Integrity verification complete", fraction=1.0)

        try:
            from database.case_manager import CaseManager

            CaseManager().refresh_case_integrity(self.case_number)
        except Exception as exc:
            self._diagnostic("WARNING", f"Case integrity refresh failed: {exc}")

        return {
            "manifest": manifest_result,
            "evidence_registered": registered_count,
            "integrity_verification": verification,
            "chain_of_custody": custody,
        }

    def _write_top_level_hash_manifest(self, manifest_result: Dict[str, Any]) -> None:
        manifest_json_path = Path(manifest_result.get("manifest_json", ""))
        if not manifest_json_path.exists():
            return
        try:
            payload = json.loads(manifest_json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self._write_json(self.device_root / "hash_manifest.json", payload)

    def _verify_integrity(self, progress_callback: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
        """Re-hash every evidence-index file, compare to its recorded digest, and persist the result."""
        verified = 0
        mismatched: List[str] = []
        missing: List[str] = []
        repository = self.evidence_manager.repository
        total = len(self.evidence_index)

        for index, item in enumerate(self.evidence_index, start=1):
            relative_path = item.get("path")
            if not relative_path:
                continue
            absolute_path = self.device_root / relative_path
            expected_sha256 = item.get("sha256") or item.get("hash")
            record = repository.find_by_case_and_path(self.case_number, self.device_id, str(absolute_path))

            if not absolute_path.exists():
                missing.append(relative_path)
                integrity_status = "missing"
            else:
                actual_sha256 = sha256_of_file(absolute_path)
                if expected_sha256 and actual_sha256 != expected_sha256:
                    mismatched.append(relative_path)
                    integrity_status = "mismatched"
                else:
                    verified += 1
                    integrity_status = "verified"

            if record is not None:
                try:
                    repository.update(record["id"], {"integrity_status": integrity_status})
                except Exception as exc:
                    self._diagnostic("WARNING", f"Integrity status update failed for {relative_path}: {exc}")

            if progress_callback and total:
                progress_callback(index, total)

        result = {"verified": verified, "mismatched": mismatched, "missing": missing}
        level = "INFO" if not mismatched and not missing else "WARNING"
        self._diagnostic(
            level,
            f"Integrity verification: verified={verified} mismatched={len(mismatched)} missing={len(missing)}",
        )
        return result

    def _write_chain_of_custody(self) -> Dict[str, Any]:
        custody_dir = self.device_root / "custody"
        custody_dir.mkdir(parents=True, exist_ok=True)
        events = get_custody_events(self.case_number, self.device_id)
        payload = {
            "case_number": self.case_number,
            "device_id": self.device_id,
            "generated_at": datetime.now().isoformat(),
            "events": events,
        }
        custody_path = custody_dir / "chain_of_custody.json"
        self._write_json(custody_path, payload)
        return {"path": str(custody_path), "event_count": len(events)}

    # -- manifest / evidence-index utilities --------------------------------

    def generate_hash_manifest(self, case_number: str, device_id: str, manifest_path: Path) -> Dict[str, Any]:
        """Build the hash manifest from already-hashed evidence-index entries.

        Every acquired file is hashed exactly once, during collection
        (see ``BaseCollector._append_evidence_index_entry``); this reuses
        those digests instead of re-reading every file a second time.
        Any file present on disk but missing from the index is hashed as
        a fallback so the manifest still reflects everything on disk.
        """
        entries: List[Dict[str, str]] = []
        indexed_relative_paths = set()

        for item in self.evidence_index:
            relative_path = item.get("path")
            if not relative_path:
                continue
            absolute_path = self.device_root / relative_path
            sha256_hex = item.get("sha256") or item.get("hash")
            md5_hex = item.get("md5")
            size = item.get("size")
            if not absolute_path.exists():
                continue
            if not sha256_hex or not md5_hex:
                sha256_hex, md5_hex, size = hash_file_dual(absolute_path)
            indexed_relative_paths.add(relative_path)
            entries.append(
                {
                    "path": str(absolute_path),
                    "sha256": sha256_hex,
                    "md5": md5_hex,
                    "size": str(size if size is not None else absolute_path.stat().st_size),
                }
            )

        if self.evidence_root.exists():
            for file_path in sorted(self.evidence_root.rglob("*")):
                if not file_path.is_file():
                    continue
                relative_path = file_path.relative_to(self.device_root).as_posix()
                if relative_path in indexed_relative_paths:
                    continue
                sha256_hex, md5_hex, size = hash_file_dual(file_path)
                entries.append({"path": str(file_path), "sha256": sha256_hex, "md5": md5_hex, "size": str(size)})

        result = self.hash_engine.write_manifest(entries=entries, manifest_path=manifest_path)
        self._log("SUCCESS", f"Hash manifest written to {manifest_path}")
        return result

    def build_evidence_index(self) -> List[Dict[str, Any]]:
        """Rebuild the full evidence index by rescanning ``evidence_root`` from disk.

        Kept as a standalone utility (e.g. for repairing an index after
        manual file changes); the normal acquisition flow uses the
        richer in-memory ``evidence_index`` accumulated during
        collection instead, since it already carries sha256/md5/
        collector/source_path metadata a disk rescan cannot recover.
        """
        entries: List[Dict[str, Any]] = []
        if not self.evidence_root.exists():
            return entries
        for file_path in sorted(self.evidence_root.rglob("*")):
            if not file_path.is_file():
                continue
            if file_path.name == "evidence_index.json":
                continue
            relative_path = file_path.relative_to(self.device_root).as_posix()
            category, subcategory = EvidenceClassifier.classify_artifact(str(file_path), file_path)
            stat_result = file_path.stat()
            sha256_hex, md5_hex, _size = hash_file_dual(file_path)
            entries.append(
                {
                    "category": category,
                    "subcategory": subcategory,
                    "path": relative_path,
                    "size": stat_result.st_size,
                    "hash": sha256_hex,
                    "sha256": sha256_hex,
                    "md5": md5_hex,
                    "created": datetime.fromtimestamp(stat_result.st_ctime).isoformat(),
                    "modified": datetime.fromtimestamp(stat_result.st_mtime).isoformat(),
                    "source": str(file_path),
                }
            )
        return entries
