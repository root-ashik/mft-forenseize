"""Acquisition diagnostics recorder and report builder (Phase 7.9).

Records every discovery and acquisition attempt per artifact without
changing the Evidence Database schema. Output is written to
``acquisition_diagnostics.json`` under the device root.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Dict, List, Optional

from core.acquisition.shell_utils import FAILURE_MISSING, normalize_failure_reason


@dataclass
class ArtifactDiagnostic:
    artifact_path: str
    application: str
    artifact_name: str
    discovery_result: str
    acquisition_attempted: bool
    success: bool
    elapsed_seconds: float
    bytes_transferred: int
    failure_reason: Optional[str]
    retry_count: int
    collector: str
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class AcquisitionDiagnosticsCollector:
    """In-memory collector for per-artifact acquisition diagnostics."""

    def __init__(self, case_number: str, device_uid: str) -> None:
        self.case_number = case_number
        self.device_uid = device_uid
        self.started_at = datetime.now().isoformat()
        self._run_start = perf_counter()
        self.artifacts: List[ArtifactDiagnostic] = []
        self.stage_timings: Dict[str, float] = {}
        self.stage_results: Dict[str, Any] = {}
        self._retry_counts: Dict[str, int] = {}
        self._active_timers: Dict[str, float] = {}
        self.current_stage: str = ""
        self.current_application: str = ""
        self.current_artifact: str = ""

    def set_progress_context(self, stage: str, application: str = "", artifact: str = "") -> None:
        self.current_stage = stage
        self.current_application = application or stage
        self.current_artifact = artifact
        try:
            from core.acquisition.collector_trace import collector_trace

            collector_trace.touch_activity(artifact=artifact, message=stage)
        except Exception:
            pass

    def begin_stage(self, stage_name: str, stage_label: str) -> None:
        self._active_timers[stage_name] = perf_counter()
        self.set_progress_context(stage_label, application=stage_label)

    def end_stage(self, stage_name: str, result: Dict[str, Any]) -> None:
        start = self._active_timers.pop(stage_name, None)
        if start is not None:
            self.stage_timings[stage_name] = round(perf_counter() - start, 3)
        self.stage_results[stage_name] = result

    def record(
        self,
        *,
        artifact_path: str,
        artifact_name: str = "",
        discovery_result: str = "unknown",
        acquisition_attempted: bool = False,
        success: bool = False,
        elapsed_seconds: float = 0.0,
        bytes_transferred: int = 0,
        failure_reason: Optional[str] = None,
        collector: str = "",
        application: Optional[str] = None,
    ) -> None:
        key = f"{collector}:{artifact_path}"
        if failure_reason and acquisition_attempted and not success:
            self._retry_counts[key] = self._retry_counts.get(key, 0) + 1
        retry_count = self._retry_counts.get(key, 0)

        self.artifacts.append(
            ArtifactDiagnostic(
                artifact_path=artifact_path,
                application=application or self.current_application or collector,
                artifact_name=artifact_name or self.current_artifact or Path(artifact_path).name,
                discovery_result=discovery_result,
                acquisition_attempted=acquisition_attempted,
                success=success,
                elapsed_seconds=round(elapsed_seconds, 3),
                bytes_transferred=bytes_transferred,
                failure_reason=normalize_failure_reason(failure_reason, artifact_path),
                retry_count=retry_count,
                collector=collector or self.current_stage,
            )
        )

    def record_discovery(self, path: str, *, file_count: int, collector: str = "", failure_reason: Optional[str] = None) -> None:
        result = failure_reason or ("found" if file_count > 0 else "empty")
        if failure_reason == "Missing" or failure_reason == FAILURE_MISSING:
            result = "Missing"
        self.record(
            artifact_path=path,
            discovery_result=result,
            acquisition_attempted=False,
            success=file_count > 0,
            failure_reason=failure_reason,
            collector=collector,
        )

    def record_attempt(
        self,
        path: str,
        *,
        collector: str = "",
        artifact_name: str = "",
        bytes_transferred: int = 0,
        elapsed_seconds: float = 0.0,
        success: bool = True,
        failure_reason: Optional[str] = None,
    ) -> None:
        self.record(
            artifact_path=path,
            artifact_name=artifact_name,
            discovery_result="found",
            acquisition_attempted=True,
            success=success,
            bytes_transferred=bytes_transferred,
            elapsed_seconds=elapsed_seconds,
            failure_reason=failure_reason,
            collector=collector,
        )

    def elapsed_total(self) -> float:
        return round(perf_counter() - self._run_start, 3)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "case_number": self.case_number,
            "device_uid": self.device_uid,
            "started_at": self.started_at,
            "generated_at": datetime.now().isoformat(),
            "elapsed_seconds": self.elapsed_total(),
            "artifacts": [item.as_dict() for item in self.artifacts],
            "stage_timings": self.stage_timings,
            "stage_results": self.stage_results,
            "artifact_count": len(self.artifacts),
            "success_count": sum(1 for item in self.artifacts if item.success),
            "failure_count": sum(1 for item in self.artifacts if item.acquisition_attempted and not item.success),
        }


def write_acquisition_diagnostics(device_root: Path, report: Dict[str, Any]) -> Path:
    path = Path(device_root) / "acquisition_diagnostics.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path
