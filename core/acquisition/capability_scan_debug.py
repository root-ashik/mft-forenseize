"""Capability scan step timing and debug report (Phase 10.1 debug)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Dict, List, Optional

from core.utils.logger import get_logger

logger = get_logger(__name__)

STEP_WARN_SECONDS = 5.0


@dataclass
class ScanStepRecord:
    name: str
    status: str = "running"
    elapsed_seconds: float = 0.0
    warning: Optional[str] = None
    error: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "warning": self.warning,
            "error": self.error,
        }


class CapabilityScanDebugger:
    """Track capability scan steps, ADB commands, and partial failures."""

    def __init__(self) -> None:
        self.steps: List[ScanStepRecord] = []
        self.completed_steps: List[str] = []
        self.failed_step: Optional[str] = None
        self.last_adb_command: Optional[str] = None
        self.exception: Optional[str] = None
        self.started_at = datetime.now().isoformat()
        self._scan_start = perf_counter()

    def run_step(self, name: str, fn: Callable[[], Any], *, optional: bool = False) -> Any:
        """Execute one scan step; log START/END and return partial result on failure."""
        record = ScanStepRecord(name=name)
        step_start = perf_counter()
        logger.info("CAPABILITY SCAN START: %s", name)
        try:
            result = fn()
            record.elapsed_seconds = perf_counter() - step_start
            record.status = "completed"
            self.completed_steps.append(name)
            logger.info("CAPABILITY SCAN END: %s (%.3fs)", name, record.elapsed_seconds)
            if record.elapsed_seconds > STEP_WARN_SECONDS:
                record.warning = f"step exceeded {STEP_WARN_SECONDS:.0f}s"
                logger.warning(
                    "CAPABILITY SCAN SLOW: %s took %.3fs (threshold %.0fs)",
                    name,
                    record.elapsed_seconds,
                    STEP_WARN_SECONDS,
                )
            self.steps.append(record)
            return result
        except Exception as exc:
            record.elapsed_seconds = perf_counter() - step_start
            record.status = "failed"
            record.error = str(exc)
            self.failed_step = name
            self.exception = str(exc)
            self.steps.append(record)
            logger.error("CAPABILITY SCAN FAILED: %s (%.3fs): %s", name, record.elapsed_seconds, exc)
            if optional:
                return None
            raise

    def skip_step(self, name: str, reason: str) -> None:
        record = ScanStepRecord(name=name, status="skipped", warning=reason)
        self.steps.append(record)
        self.completed_steps.append(name)
        logger.info("CAPABILITY SCAN SKIP: %s — %s", name, reason)

    def snapshot(self) -> Dict[str, Any]:
        total_elapsed = perf_counter() - self._scan_start
        return {
            "started_at": self.started_at,
            "completed_at": datetime.now().isoformat(),
            "total_elapsed_seconds": round(total_elapsed, 3),
            "completed_steps": list(self.completed_steps),
            "failed_step": self.failed_step,
            "last_adb_command": self.last_adb_command,
            "exception": self.exception,
            "steps": [step.as_dict() for step in self.steps],
            "scan_mode": "lightweight",
        }


def write_capability_scan_debug(device_root: Path | str, payload: Dict[str, Any]) -> Path:
    path = Path(device_root) / "capability_scan_debug.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path
