"""Persist connector lifecycle state on disk."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from core.connector.constants import CONNECTOR_STATE_FILENAME
from core.connector.models import ConnectorLifecycleRecord, WorkflowCompletionState


def connector_state_path(device_root: Path) -> Path:
    return device_root / CONNECTOR_STATE_FILENAME


def load_connector_record(device_root: Path) -> ConnectorLifecycleRecord:
    path = connector_state_path(device_root)
    if not path.exists():
        return ConnectorLifecycleRecord()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return ConnectorLifecycleRecord.from_dict(payload.get("lifecycle") or payload)
    except (OSError, json.JSONDecodeError):
        return ConnectorLifecycleRecord()


def save_connector_record(device_root: Path, record: ConnectorLifecycleRecord) -> None:
    path = connector_state_path(device_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
    existing["lifecycle"] = record.to_dict()
    with path.open("w", encoding="utf-8") as handle:
        json.dump(existing, handle, indent=2)


def load_workflow_state(device_root: Path) -> WorkflowCompletionState:
    path = connector_state_path(device_root)
    if not path.exists():
        return WorkflowCompletionState()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        wf = payload.get("workflow") or {}
        return WorkflowCompletionState(
            evidence_transferred=bool(wf.get("evidence_transferred")),
            hash_complete=bool(wf.get("hash_complete")),
            database_registration_complete=bool(wf.get("database_registration_complete")),
            parser_complete=bool(wf.get("parser_complete")),
            timeline_complete=bool(wf.get("timeline_complete")),
            trail_complete=bool(wf.get("trail_complete")),
            validation_complete=bool(wf.get("validation_complete")),
            diagnostics_written=bool(wf.get("diagnostics_written")),
            reports_written=bool(wf.get("reports_written")),
            case_finalized=bool(wf.get("case_finalized")),
            acquisition_status=str(wf.get("acquisition_status") or "pending"),
        )
    except (OSError, json.JSONDecodeError):
        return WorkflowCompletionState()


def save_workflow_state(device_root: Path, state: WorkflowCompletionState) -> None:
    path = connector_state_path(device_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            existing = {}
    existing["workflow"] = state.to_dict()
    with path.open("w", encoding="utf-8") as handle:
        json.dump(existing, handle, indent=2)
