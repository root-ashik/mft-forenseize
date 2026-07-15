"""WhatsApp production acquisition engine (Phase 5.2)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Dict, List, Optional

from core.acquisition.base import CollectorContext
from core.acquisition.whatsapp.acquisition import WhatsAppArtifactAcquirer
from core.acquisition.whatsapp.acquisition_report import write_acquisition_reports
from core.acquisition.whatsapp.acquisition_summary import build_acquisition_summary
from core.acquisition.whatsapp.artifact_queue import (
    STATUS_ACQUIRED,
    STATUS_PENDING,
    QueueItem,
    build_queue_from_discovery,
    load_checkpoint,
    save_checkpoint,
)
from core.acquisition.whatsapp.artifact_validator import ValidationResult, validate_acquired_artifact
from core.acquisition.pipeline_audit import pipeline_audit
from core.acquisition.whatsapp.discovery import WhatsAppDiscovery


_COLLECTING_LABELS = {
    "media_directory": "Collecting WhatsApp Media",
    "sqlite_database": "Collecting WhatsApp Databases",
    "contact_database": "Collecting WhatsApp Databases",
    "encrypted_backup": "Collecting WhatsApp Backups",
    "backup_directory": "Collecting WhatsApp Backups",
    "exported_chat": "Collecting WhatsApp Chat Exports",
    "wal_file": "Collecting WhatsApp Databases",
    "shm_file": "Collecting WhatsApp Databases",
}


class WhatsAppAcquisitionEngine:
    """Transform WhatsApp discovery into hashed, validated forensic evidence."""

    def __init__(
        self,
        ctx: CollectorContext,
        *,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        resume: bool = False,
        include_business: bool = True,
    ) -> None:
        self.ctx = ctx
        self.progress_callback = progress_callback
        self.resume = resume
        self.include_business = include_business
        self._start_time = perf_counter()
        self._bytes_transferred = 0
        self._completed_files = 0

    def run(self) -> Dict[str, Any]:
        """Execute discovery → queue → acquire → validate → register → report."""
        self.ctx.log("INFO", "WhatsApp acquisition engine starting")
        self.ctx.write_log("whatsapp_acquisition", "started")

        pipeline_audit.stage_start(
            "WhatsApp Discovery",
            collector="whatsapp_media",
            application="WhatsApp",
        )
        discovery = WhatsAppDiscovery(
            self.ctx.run_adb,
            self.ctx.storage_root,
            log=self.ctx.log,
            diagnostic=self.ctx.diagnostic,
            timeout=self.ctx.discovery_timeout,
            include_business=self.include_business,
            allow_sandbox_access=(
                self.ctx.android_profile is not None
                and getattr(self.ctx.android_profile, "root_state", "") == "ROOTED"
            ),
        ).discover()
        pipeline_audit.stage_end("WhatsApp Discovery", detail=f"artifacts={len(discovery.get('artifacts') or [])}")

        queue = build_queue_from_discovery(discovery)
        checkpoint = load_checkpoint(self.ctx.device_root)
        completed_map: Dict[str, Any] = checkpoint.get("completed") or {}

        acquirer = WhatsAppArtifactAcquirer(self.ctx)
        validations: List[ValidationResult] = []
        hash_records: List[Dict[str, Any]] = []

        pending_items = [item for item in queue if item.status == STATUS_PENDING]
        total_pending = len(pending_items)

        pipeline_audit.stage_start(
            "WhatsApp Acquisition",
            collector="whatsapp_media",
            application="WhatsApp",
            detail=f"pending={total_pending}",
        )
        self._emit_collecting_message("Collecting WhatsApp Media")
        for index, item in enumerate(queue, start=1):
            if self.resume and item.artifact_id in completed_map:
                cached = completed_map[item.artifact_id]
                item.status = cached.get("status", item.status)
                item.reason = cached.get("reason", item.reason)
                item.destination_path = cached.get("destination_path", "")
                item.sha256 = cached.get("sha256", "")
                item.parser_ready = bool(cached.get("parser_ready"))
                item.recoverability = cached.get("recoverability", item.recoverability)
                self._emit_progress(item, index, len(queue), resumed=True)
                continue

            if item.status == STATUS_PENDING:
                self._emit_progress(item, index, len(queue))
                item = acquirer.acquire(item)

            validation = self._validate_item(item)
            validations.append(validation)

            if item.status == STATUS_ACQUIRED and item.sha256:
                hash_records.append(
                    {
                        "artifact_id": item.artifact_id,
                        "path": item.path,
                        "destination_path": item.destination_path,
                        "sha256": item.sha256,
                        "size": item.estimated_size,
                        "artifact_type": item.artifact_type,
                        "application": item.application,
                        "parser_ready": item.parser_ready,
                        "recoverability": item.recoverability,
                        "timestamp": item.acquired_at or datetime.now().isoformat(),
                    }
                )
                self._bytes_transferred += item.estimated_size or 0
                self._completed_files += max(item.files_acquired, 1)

            completed_map[item.artifact_id] = item.to_dict()
            save_checkpoint(self.ctx.device_root, {"completed": completed_map, "updated_at": datetime.now().isoformat()})
            self._emit_progress(item, index, len(queue), completed=True)

        pipeline_audit.stage_end(
            "WhatsApp Acquisition",
            status="success" if self._completed_files else "partial",
            detail=f"acquired={self._completed_files}",
        )

        summary = build_acquisition_summary(
            queue,
            case_number=self.ctx.case_number,
            device_uid=self.ctx.device_id,
            storage_root=self.ctx.storage_root,
        )
        report_paths = write_acquisition_reports(
            self.ctx.evidence_root,
            queue=queue,
            validations=validations,
            hashes=hash_records,
            summary=summary,
        )

        any_acquired = summary.get("artifacts_acquired", 0) > 0
        status = "success" if any_acquired else "partial"
        self.ctx.write_log("whatsapp_acquisition", status)
        if any_acquired:
            self.ctx.log("SUCCESS", "WhatsApp acquisition engine completed")
        else:
            self.ctx.log("WARNING", "WhatsApp acquisition engine completed with no acquired artifacts")

        return {
            "status": status,
            "path": str(self.ctx.evidence_root),
            "discovery": discovery,
            "queue_size": len(queue),
            "pending_count": total_pending,
            "summary": summary,
            "report_paths": report_paths,
            "artifacts_acquired": summary.get("artifacts_acquired", 0),
            "parser_ready_count": summary.get("parser_ready_count", 0),
            "warnings": [
                f"{item.path}: {item.status} ({item.reason})"
                for item in queue
                if item.status not in {STATUS_ACQUIRED, STATUS_PENDING}
            ],
        }

    def _validate_item(self, item: QueueItem) -> ValidationResult:
        if item.status != STATUS_ACQUIRED:
            return ValidationResult(
                artifact_id=item.artifact_id,
                path=item.path,
                valid=True,
                file_exists=False,
                readable=False,
                hash_generated=bool(item.sha256),
                copied_successfully=False,
                evidence_registered=False,
            )

        local_path = None
        if item.destination_path:
            candidate = self.ctx.device_root / item.destination_path
            if candidate.exists():
                local_path = candidate
        return validate_acquired_artifact(
            artifact_id=item.artifact_id,
            local_path=local_path,
            sha256=item.sha256,
            expected_size=item.estimated_size,
            evidence_registered=item.evidence_id is not None,
        )

    def _emit_collecting_message(self, message: str) -> None:
        from core.acquisition.collector_trace import collector_trace

        collector_trace.touch_activity(message=message)
        emit = self.ctx.emit_acquisition_message or self.ctx.emit_pipeline_message
        if emit is not None:
            try:
                emit(message)
            except Exception:
                pass

    def _emit_progress(
        self,
        item: QueueItem,
        index: int,
        total: int,
        *,
        resumed: bool = False,
        completed: bool = False,
    ) -> None:
        label = _COLLECTING_LABELS.get(item.artifact_type)
        if label:
            self._emit_collecting_message(label)
        if self.progress_callback is None:
            return
        elapsed = perf_counter() - self._start_time
        remaining = max(total - index, 0)
        payload = {
            "current_artifact": item.artifact_name or item.artifact_type,
            "current_file": item.path,
            "files_completed": index if completed else max(index - 1, 0),
            "files_remaining": remaining,
            "transferred_bytes": self._bytes_transferred,
            "elapsed_seconds": round(elapsed, 2),
            "speed_bytes_per_sec": round(self._bytes_transferred / elapsed, 2) if elapsed > 0 else 0.0,
            "eta_seconds": round((elapsed / index) * remaining, 1) if index > 0 and remaining else None,
            "artifact_status": item.status,
            "resumed": resumed,
        }
        try:
            self.progress_callback(payload)
        except Exception:
            pass
