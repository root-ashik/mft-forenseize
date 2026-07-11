"""Persisted acquisition state for resuming interrupted acquisitions.

ADB ``pull`` is not byte-resumable, so the correct resume granularity is
whole-stage and whole-file, not partial-file byte ranges:

* Stage-level: a stage that finished successfully in a previous attempt
  is skipped entirely on resume.
* File-level (within a still-pending pull stage): any file already
  present in the previous run's ``evidence_index.json`` is skipped
  rather than re-pulled and re-hashed.

State is written after every stage (success or error) so a crash or
forced stop mid-acquisition always leaves a resumable checkpoint.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

STATE_FILENAME = "acquisition_state.json"


@dataclass
class AcquisitionState:
    profile: str
    started_at: str
    updated_at: str
    stages: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def start_new(cls, profile: str) -> "AcquisitionState":
        now = datetime.now().isoformat()
        return cls(profile=profile, started_at=now, updated_at=now, stages={})

    @classmethod
    def load(cls, path: Path) -> Optional["AcquisitionState"]:
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

        return cls(
            profile=payload.get("profile", "full_logical"),
            started_at=payload.get("started_at", ""),
            updated_at=payload.get("updated_at", ""),
            stages=payload.get("stages", {}) or {},
        )

    def mark_stage(self, name: str, status: str) -> None:
        """Record a stage transition. ``status`` is one of running/success/error."""
        now = datetime.now().isoformat()
        entry = self.stages.setdefault(name, {"status": "pending", "started_at": None, "completed_at": None})
        if status == "running":
            entry["started_at"] = now
        entry["status"] = status
        if status in ("success", "error"):
            entry["completed_at"] = now
        self.updated_at = now

    def is_stage_complete(self, name: str) -> bool:
        return self.stages.get(name, {}).get("status") == "success"

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "profile": self.profile,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
            "stages": self.stages,
        }
        with path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)


def load_previous_evidence_index(device_root: Path) -> List[Dict[str, Any]]:
    """Load a prior run's ``evidence_index.json`` for file-level resume.

    Returns an empty list (never raises) if the file is missing or
    unreadable -- a resume attempt should always degrade gracefully to a
    full re-run of the still-pending stages.
    """
    index_path = device_root / "evidence_index.json"
    if not index_path.exists():
        return []
    try:
        payload = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return payload if isinstance(payload, list) else []


def completed_relative_paths(evidence_index: List[Dict[str, Any]]) -> Set[str]:
    """Destination-relative paths already present in a prior evidence index."""
    return {entry.get("path") for entry in evidence_index if entry.get("path")}
