"""Live acquisition debug report (Phase 10.0)."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Any, Dict, Optional

from core.acquisition.adb_safety import adb_command_logger
from core.acquisition.collector_trace import collector_trace
from core.acquisition.pipeline_audit import pipeline_audit
from core.debug.context import runtime_context
from core.debug.heartbeat import heartbeat_registry
from core.debug.memory_monitor import memory_monitor
from core.debug.watchdog import acquisition_watchdog

DEBUG_REPORT_FILENAME = "acquisition_debug_report.json"
_PROCESS_START = perf_counter()


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def build_acquisition_debug_report(device_root: Path) -> Dict[str, Any]:
    """Assemble a single debug snapshot for investigators."""
    device_root = Path(device_root)
    ctx = runtime_context.context.snapshot()
    audit = pipeline_audit.snapshot()
    memory_snapshot = {}
    try:
        memory_snapshot = memory_monitor.snapshot() if hasattr(memory_monitor, "snapshot") else {}
    except Exception:
        memory_snapshot = {}

    return {
        "generated_at": datetime.now().isoformat(),
        "elapsed_seconds": round(perf_counter() - _PROCESS_START, 3),
        "last_completed_stage": audit.get("last_completed_stage") or "",
        "current_stage": audit.get("current_stage") or ctx.get("current_stage") or "",
        "current_collector": ctx.get("current_collector") or "",
        "current_application": ctx.get("current_application") or "",
        "current_artifact": ctx.get("current_artifact") or "",
        "current_file": ctx.get("current_file") or "",
        "current_adb_command": ctx.get("current_adb_command") or adb_command_logger.last_command(),
        "last_completed_collector": collector_trace.snapshot().get("last_completed_collector") or "",
        "running_thread": audit.get("active_stages") or [],
        "progress_percent": ctx.get("progress_percent") or 0,
        "bytes_transferred": ctx.get("bytes_transferred") or 0,
        "evidence_count": ctx.get("evidence_count") or 0,
        "memory": memory_snapshot,
        "process": {
            "pid": os.getpid(),
            "python": sys.version.split()[0],
        },
        "watchdog": acquisition_watchdog.snapshot(),
        "pipeline_audit": audit,
        "recent_adb_commands": adb_command_logger.recent(20),
        "collector_trace": collector_trace.snapshot(),
        "heartbeat": heartbeat_registry.snapshot() if hasattr(heartbeat_registry, "snapshot") else {},
        "stability_logs": {
            "watchdog": str(device_root / "logs" / "acquisition_watchdog.json"),
            "adb_command_log": str(device_root / "logs" / "adb_command_log.jsonl"),
            "pipeline_audit": str(device_root / "logs" / "pipeline_audit.json"),
            "heartbeat": str(device_root / "logs" / "heartbeat.json"),
            "memory_monitor": str(device_root / "logs" / "memory_monitor.json"),
            "collector_trace": str(device_root / "collector_trace.json"),
        },
    }


def write_acquisition_debug_report(device_root: Path) -> Path:
    """Write ``acquisition_debug_report.json`` under the device root."""
    device_root = Path(device_root)
    payload = build_acquisition_debug_report(device_root)
    path = device_root / DEBUG_REPORT_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path
