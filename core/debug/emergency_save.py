"""Emergency acquisition checkpoint written before every stage."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.acquisition.state import STATE_FILENAME, AcquisitionState
from core.debug.context import runtime_context


def write_emergency_state(
    state: AcquisitionState,
    state_path: Path,
    *,
    current_stage: str,
    evidence_count: int = 0,
    bytes_transferred: int = 0,
    current_collector: str = "",
    current_file: str = "",
    completed_stages: Optional[List[str]] = None,
    queue_length: int = 0,
) -> None:
    """Persist an enriched checkpoint immediately before entering a stage."""
    ctx = runtime_context.context
    runtime_context.update(
        current_stage=current_stage,
        current_collector=current_collector or ctx.current_collector,
        current_file=current_file or ctx.current_file,
        evidence_count=evidence_count,
        bytes_transferred=bytes_transferred,
        queue_length=queue_length,
    )
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload: Dict[str, Any] = {
        "profile": state.profile,
        "started_at": state.started_at,
        "updated_at": datetime.now().isoformat(),
        "stages": state.stages,
        "emergency": {
            "current_stage": current_stage,
            "current_collector": current_collector or ctx.current_collector,
            "current_file": current_file or ctx.current_file,
            "evidence_count": evidence_count,
            "bytes_transferred": bytes_transferred,
            "completed_stages": completed_stages or list(ctx.completed_stages),
            "queue_length": queue_length,
            "progress_percent": ctx.progress_percent,
            "saved_at": datetime.now().isoformat(),
        },
    }
    with state_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)


def load_emergency_info(state_path: Path) -> Optional[Dict[str, Any]]:
    if not state_path.exists():
        return None
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    emergency = payload.get("emergency")
    if isinstance(emergency, dict):
        return emergency
    return None


def emergency_state_path(device_root: Path) -> Path:
    return device_root / STATE_FILENAME
