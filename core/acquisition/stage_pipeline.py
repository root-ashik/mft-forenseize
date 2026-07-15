"""Production acquisition stage pipeline (Phase 8.3).

Decomposes the monolithic acquisition run into independent stages with
checkpointing, connector-first ordering, and lightweight pre-scanning.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Dict, List, Optional, Set

from core.acquisition.progress_engine import ProductionProgressEngine
from core.acquisition.scheduler import AcquisitionSchedule, AcquisitionScheduler
from core.acquisition.state import STATE_FILENAME, AcquisitionState

from core.acquisition.pipeline_audit import pipeline_audit

CHECKPOINT_FILENAME = "acquisition_checkpoint.json"

STAGE_LABELS = {
    "case_preparation": "Case Preparation",
    "device_validation": "Device Validation",
    "connector": "Connector",
    "adb_acquisition": "ADB Acquisition",
    "evidence_registration": "Evidence Registration",
    "parser": "Parser",
    "reports": "Reports",
}

PRODUCTION_PIPELINE_STAGES: tuple = (
    "case_preparation",
    "device_validation",
    "connector",
    "adb_acquisition",
    "evidence_registration",
    "parser",
    "reports",
)


@dataclass
class StageResult:
    name: str
    status: str
    duration_seconds: float = 0.0
    reason: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "duration_seconds": round(self.duration_seconds, 3),
            "reason": self.reason,
            **self.payload,
        }


class ProductionStagePipeline:
    """Orchestrates the seven production acquisition stages."""

    def __init__(
        self,
        *,
        device_root: Path,
        emit_progress: Callable[..., None],
        log: Callable[[str, str], str],
        diagnostic: Callable[..., str],
    ) -> None:
        self.device_root = device_root
        self.emit_progress = emit_progress
        self.log = log
        self.diagnostic = diagnostic
        self.progress_engine = ProductionProgressEngine()
        self.stage_results: Dict[str, StageResult] = {}
        self.checkpoint_path = device_root / CHECKPOINT_FILENAME

    def is_stage_complete(self, stage: str, state: AcquisitionState) -> bool:
        checkpoint = self._load_checkpoint()
        if checkpoint.get("completed_stages", {}).get(stage):
            return True
        return state.is_stage_complete(stage)

    def mark_complete(self, stage: str, result: StageResult, state: AcquisitionState) -> None:
        self.stage_results[stage] = result
        state.mark_stage(stage, "success" if result.status in {"success", "skipped", "partial"} else "error")
        state.save(self.device_root / STATE_FILENAME)
        checkpoint = self._load_checkpoint()
        completed = checkpoint.setdefault("completed_stages", {})
        completed[stage] = result.as_dict()
        checkpoint["updated_at"] = datetime.now().isoformat()
        self._write_checkpoint(checkpoint)

    def run_stage(
        self,
        stage: str,
        handler: Callable[[], Dict[str, Any]],
        state: AcquisitionState,
        *,
        resume: bool = False,
        skip_if_complete: bool = True,
    ) -> StageResult:
        if resume and skip_if_complete and self.is_stage_complete(stage, state):
            self.diagnostic("INFO", f"RESUME SKIP PIPELINE STAGE: {stage}")
            cached = self._load_checkpoint().get("completed_stages", {}).get(stage, {})
            return StageResult(
                name=stage,
                status=cached.get("status", "success"),
                reason="resumed",
                payload={"resumed": True},
            )

        label = STAGE_LABELS.get(stage, stage.replace("_", " ").title())
        pipeline_audit.stage_start(label, detail=stage)
        self.progress_engine.set_stage(stage, fraction=0.0)
        self.emit_progress(stage=stage, fraction=0.0, message=f"Starting {label}")
        state.mark_stage(stage, "running")
        state.save(self.device_root / STATE_FILENAME)
        start = perf_counter()
        try:
            payload = handler() or {}
            status = payload.get("status", "success")
            result = StageResult(
                name=stage,
                status=status,
                duration_seconds=perf_counter() - start,
                payload=payload if isinstance(payload, dict) else {"result": payload},
            )
        except Exception as exc:
            result = StageResult(
                name=stage,
                status="failed",
                duration_seconds=perf_counter() - start,
                reason=str(exc),
            )
            self.diagnostic("WARNING", f"Pipeline stage {stage} failed: {exc}")
            self.log("INFO", f"Continuing after {stage} failure")

        pipeline_audit.stage_end(label, status=result.status, detail=result.reason or stage)
        self.progress_engine.set_stage(stage, fraction=1.0)
        self.emit_progress(stage=stage, fraction=1.0, message=f"Completed {stage.replace('_', ' ')}")
        self.mark_complete(stage, result, state)
        return result

    def build_schedule(
        self,
        investigation_type: Optional[str],
        profile: str,
        custom_stages: Optional[List[str]],
    ) -> AcquisitionSchedule:
        scheduler = AcquisitionScheduler(investigation_type=investigation_type, profile=profile)
        return scheduler.build(custom_stages=custom_stages)

    def lightweight_inventory_from_capability(self, capability_report: Dict[str, Any]) -> Dict[str, Any]:
        """Avoid full-device recursive scan when wizard capability report exists."""
        return {
            "source": "capability_report",
            "total_estimated_files": int(capability_report.get("total_estimated_files") or 0),
            "total_estimated_bytes": int(capability_report.get("total_estimated_bytes") or 0),
            "entries": capability_report.get("storage_inventory", {}).get("entries", []),
            "lightweight": True,
        }

    def summary(self) -> Dict[str, Any]:
        return {
            "stages": {name: result.as_dict() for name, result in self.stage_results.items()},
            "checkpoint": self._load_checkpoint(),
        }

    def _load_checkpoint(self) -> Dict[str, Any]:
        if not self.checkpoint_path.exists():
            return {"completed_stages": {}}
        try:
            return json.loads(self.checkpoint_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"completed_stages": {}}

    def _write_checkpoint(self, payload: Dict[str, Any]) -> None:
        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        with self.checkpoint_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
