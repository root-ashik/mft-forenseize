"""Verify workflow completion before allowing connector uninstall."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from core.connector.models import WorkflowCompletionState
from core.connector.persistence import load_workflow_state, save_workflow_state


def verify_connector_export(collect_result: Dict[str, Any]) -> Dict[str, Any]:
    """Verify connector export package after collection."""
    pulled = collect_result.get("pulled_files") or []
    verified_files = [path for path in pulled if path]
    status = collect_result.get("status", "partial")
    valid = status in {"success", "partial"} and len(verified_files) > 0
    return {
        "status": "verified" if valid else "unverified",
        "file_count": len(verified_files),
        "session_id": collect_result.get("session_id"),
        "export_verified": valid,
    }


def can_uninstall_connector(device_root: Path) -> tuple[bool, List[str]]:
    """Return whether uninstall is safe and any blocking tasks."""
    state = load_workflow_state(device_root)
    if state.acquisition_status != "success":
        return False, ["acquisition_not_complete"]
    if not state.all_complete():
        return False, state.incomplete_tasks()
    return True, []


def update_workflow_from_engine_result(
    device_root: Path,
    engine_result: Dict[str, Any],
    *,
    acquisition_status: str = "success",
    evidence_count: int = 0,
) -> WorkflowCompletionState:
    """Populate workflow flags from a completed acquisition engine result."""
    state = WorkflowCompletionState(
        evidence_transferred=evidence_count > 0
        or bool(engine_result.get("results")),
        hash_complete=bool(engine_result.get("integrity_verification") or engine_result.get("manifest")),
        database_registration_complete=bool(engine_result.get("acquisition_run")),
        parser_complete=bool(engine_result.get("messaging") or engine_result.get("browser") or engine_result.get("system")),
        timeline_complete=bool((engine_result.get("timeline") or {}).get("new_events") is not None),
        trail_complete=bool((engine_result.get("trails") or {}).get("trails_created") is not None
                            or (engine_result.get("trails") or {}).get("trails_total") is not None),
        validation_complete=bool(engine_result.get("quality_score")),
        diagnostics_written=bool(engine_result.get("acquisition_diagnostics")),
        reports_written=bool(engine_result.get("coverage_report")),
        case_finalized=acquisition_status == "success",
        acquisition_status=acquisition_status,
    )
    save_workflow_state(device_root, state)
    return state


def mark_workflow_partial(device_root: Path, reason: str = "error") -> None:
    state = load_workflow_state(device_root)
    state.acquisition_status = reason
    save_workflow_state(device_root, state)
