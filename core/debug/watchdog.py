"""Acquisition watchdog — records stage START/END and last active stage."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Dict, List, Optional

from core.debug.context import runtime_context

WATCHDOG_FILENAME = "acquisition_watchdog.json"

STAGE_NAMES = (
    "Discovery",
    "Inventory",
    "Queue",
    "Acquisition",
    "Hashing",
    "Evidence Registration",
    "Messaging Parser",
    "Browser Parser",
    "System Parser",
    "Timeline",
    "Trail",
)


class AcquisitionWatchdog:
    """Tracks acquisition phases for crash recovery and debugging."""

    def __init__(self, device_root: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._device_root = device_root
        self._events: List[Dict[str, Any]] = []
        self._active_stage: Optional[str] = None
        self._stage_started_at: Optional[float] = None

    def bind(self, device_root: Path) -> None:
        with self._lock:
            self._device_root = device_root

    def stage_start(self, stage: str, *, detail: str = "") -> None:
        with self._lock:
            now = datetime.now().isoformat()
            self._active_stage = stage
            self._stage_started_at = perf_counter()
            event = {"event": "START", "stage": stage, "timestamp": now, "detail": detail}
            self._events.append(event)
            runtime_context.update(current_stage=stage)
            self._persist()

    def stage_end(self, stage: str, *, detail: str = "", status: str = "success") -> None:
        with self._lock:
            now = datetime.now().isoformat()
            duration = None
            if self._stage_started_at is not None and self._active_stage == stage:
                duration = round(perf_counter() - self._stage_started_at, 3)
            event = {
                "event": "END",
                "stage": stage,
                "timestamp": now,
                "detail": detail,
                "status": status,
                "duration_seconds": duration,
            }
            self._events.append(event)
            if self._active_stage == stage:
                self._active_stage = None
                self._stage_started_at = None
            ctx = runtime_context.context
            if stage not in ctx.completed_stages:
                ctx.completed_stages.append(stage)
            self._persist()

    def record_activity(self, message: str) -> None:
        with self._lock:
            self._events.append(
                {
                    "event": "ACTIVITY",
                    "stage": self._active_stage or "",
                    "timestamp": datetime.now().isoformat(),
                    "detail": message,
                }
            )
            self._persist()

    def last_running_stage(self) -> Optional[str]:
        with self._lock:
            return self._active_stage

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "last_running_stage": self._active_stage,
                "events": list(self._events[-200:]),
                "updated_at": datetime.now().isoformat(),
            }

    def _persist(self) -> None:
        if self._device_root is None:
            return
        path = self._device_root / "logs" / WATCHDOG_FILENAME
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = self.snapshot()
            with path.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2)
        except Exception:
            pass

    def flush_on_crash(self) -> None:
        with self._lock:
            if self._active_stage:
                self._events.append(
                    {
                        "event": "INTERRUPTED",
                        "stage": self._active_stage,
                        "timestamp": datetime.now().isoformat(),
                        "detail": "Application terminated unexpectedly during this stage",
                    }
                )
            self._persist()


acquisition_watchdog = AcquisitionWatchdog()
