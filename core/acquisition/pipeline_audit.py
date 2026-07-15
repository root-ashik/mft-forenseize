"""Pipeline stage instrumentation (Phase 10.0).

Records START/END for every acquisition stage with timing, thread, and context.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Dict, List, Optional

from core.debug.context import runtime_context
from core.debug.watchdog import acquisition_watchdog

AUDIT_FILENAME = "pipeline_audit.json"

# Expected max duration (seconds) before watchdog warning — never blocks UI.
STAGE_DURATION_WARNINGS: Dict[str, float] = {
    "Case Preparation": 30.0,
    "Device Validation": 60.0,
    "Connector": 120.0,
    "Discovery": 180.0,
    "WhatsApp Discovery": 120.0,
    "WhatsApp Acquisition": 600.0,
    "Acquisition": 900.0,
    "Hashing": 300.0,
    "Evidence Registration": 120.0,
    "Parser": 300.0,
    "Timeline": 180.0,
    "Reports": 120.0,
}


class PipelineAudit:
    """Structured stage audit log for production stabilization."""

    def __init__(self, device_root: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._device_root = device_root
        self._events: List[Dict[str, Any]] = []
        self._active: Dict[str, float] = {}
        self._last_completed: str = ""
        self._warnings: List[Dict[str, Any]] = []

    def bind(self, device_root: Path) -> None:
        with self._lock:
            self._device_root = device_root

    def stage_start(
        self,
        stage: str,
        *,
        collector: str = "",
        application: str = "",
        artifact: str = "",
        detail: str = "",
    ) -> None:
        with self._lock:
            now = datetime.now().isoformat()
            thread = threading.current_thread().name
            self._active[stage] = perf_counter()
            event = {
                "event": "START",
                "stage": stage,
                "timestamp": now,
                "thread": thread,
                "collector": collector,
                "application": application,
                "artifact": artifact,
                "detail": detail,
            }
            self._events.append(event)
            runtime_context.update(
                current_stage=stage,
                current_collector=collector or runtime_context.context.current_collector,
                current_application=application or runtime_context.context.current_application,
                current_artifact=artifact or runtime_context.context.current_artifact,
            )
            acquisition_watchdog.stage_start(stage, detail=detail or collector or application)
            self._persist()

    def stage_end(
        self,
        stage: str,
        *,
        status: str = "success",
        detail: str = "",
        collector: str = "",
        application: str = "",
        artifact: str = "",
    ) -> None:
        with self._lock:
            now = datetime.now().isoformat()
            thread = threading.current_thread().name
            started = self._active.pop(stage, None)
            duration = round(perf_counter() - started, 3) if started is not None else None
            event = {
                "event": "END",
                "stage": stage,
                "timestamp": now,
                "thread": thread,
                "status": status,
                "duration_seconds": duration,
                "collector": collector,
                "application": application,
                "artifact": artifact,
                "detail": detail,
            }
            self._events.append(event)
            self._last_completed = stage
            if duration is not None:
                warn_limit = STAGE_DURATION_WARNINGS.get(stage)
                if warn_limit and duration > warn_limit:
                    warning = {
                        "stage": stage,
                        "duration_seconds": duration,
                        "expected_max_seconds": warn_limit,
                        "timestamp": now,
                        "detail": detail,
                    }
                    self._warnings.append(warning)
                    acquisition_watchdog.record_activity(
                        f"WARNING: {stage} exceeded expected duration ({duration:.1f}s > {warn_limit}s)"
                    )
            acquisition_watchdog.stage_end(stage, detail=detail, status=status)
            self._persist()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            active_stage = next(iter(self._active.keys()), "")
            return {
                "last_completed_stage": self._last_completed,
                "current_stage": active_stage,
                "active_stages": list(self._active.keys()),
                "warnings": list(self._warnings[-50:]),
                "events": list(self._events[-500:]),
                "updated_at": datetime.now().isoformat(),
            }

    def _persist(self) -> None:
        if self._device_root is None:
            return
        path = self._device_root / "logs" / AUDIT_FILENAME
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8") as handle:
                json.dump(self.snapshot(), handle, indent=2)
        except Exception:
            pass


pipeline_audit = PipelineAudit()
