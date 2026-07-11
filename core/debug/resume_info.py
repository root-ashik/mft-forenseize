"""Detect interrupted acquisitions and build resume information for the UI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.acquisition.state import STATE_FILENAME, AcquisitionState, load_previous_evidence_index
from core.debug.emergency_save import load_emergency_info
from core.debug.watchdog import WATCHDOG_FILENAME


def _last_completed_stage(stages: Dict[str, Any]) -> Optional[str]:
    completed = [
        name
        for name, entry in stages.items()
        if isinstance(entry, dict) and entry.get("status") == "success"
    ]
    return completed[-1] if completed else None


def _running_or_failed_stage(stages: Dict[str, Any]) -> Optional[str]:
    for name, entry in stages.items():
        if isinstance(entry, dict) and entry.get("status") in {"running", "error"}:
            return name
    return None


def detect_crash_report(device_root: Path) -> bool:
    return (device_root / "logs" / "crash_report.json").exists()


def build_resume_information(device_root: Path) -> Optional[Dict[str, Any]]:
    """Return resume metadata when a prior acquisition terminated unexpectedly."""
    state_path = device_root / STATE_FILENAME
    state = AcquisitionState.load(state_path)
    if state is None:
        return None

    running_stage = _running_or_failed_stage(state.stages)
    crash_detected = detect_crash_report(device_root)
    emergency = load_emergency_info(state_path) or {}

    if not crash_detected and not running_stage:
        return None

    evidence_index = load_previous_evidence_index(device_root)
    last_collector = emergency.get("current_collector") or ""
    last_stage = emergency.get("current_stage") or running_stage or _last_completed_stage(state.stages) or ""

    watchdog_stage = ""
    watchdog_path = device_root / "logs" / WATCHDOG_FILENAME
    if watchdog_path.exists():
        try:
            payload = json.loads(watchdog_path.read_text(encoding="utf-8"))
            watchdog_stage = payload.get("last_running_stage") or ""
        except (OSError, json.JSONDecodeError):
            pass

    return {
        "terminated_unexpectedly": True,
        "message": "Previous acquisition terminated unexpectedly.",
        "last_completed_stage": _last_completed_stage(state.stages) or "",
        "last_running_stage": watchdog_stage or running_stage or last_stage,
        "last_collector": last_collector,
        "evidence_recovered": len(evidence_index),
        "resume_available": True,
        "profile": state.profile,
        "crash_report_exists": crash_detected,
    }


def list_device_resume_candidates(case_path: Path) -> List[Dict[str, Any]]:
    devices_root = case_path / "devices"
    if not devices_root.exists():
        return []
    candidates: List[Dict[str, Any]] = []
    for device_dir in devices_root.iterdir():
        if not device_dir.is_dir():
            continue
        info = build_resume_information(device_dir)
        if info:
            info["device_id"] = device_dir.name
            candidates.append(info)
    return candidates
