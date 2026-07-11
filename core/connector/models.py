"""Connector lifecycle data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional


@dataclass
class ConnectorSession:
    """Unique acquisition session paired with one connector run."""

    session_id: str
    case_number: str
    device_id: str
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    paired: bool = False
    export_path: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "case_number": self.case_number,
            "device_id": self.device_id,
            "created_at": self.created_at,
            "paired": self.paired,
            "export_path": self.export_path,
        }


@dataclass
class ConnectorLifecycleRecord:
    """Persisted connector lifecycle for a case/device acquisition."""

    connector_installed: bool = False
    connector_version: str = ""
    installation_time: Optional[str] = None
    collection_start: Optional[str] = None
    collection_end: Optional[str] = None
    connector_removed: Optional[bool] = None
    removal_time: Optional[str] = None
    install_skipped: bool = False
    install_error: Optional[str] = None
    uninstall_error: Optional[str] = None
    session_id: Optional[str] = None
    investigator_install_choice: Optional[str] = None
    investigator_removal_choice: Optional[str] = None
    artifacts_collected: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "connector_installed": self.connector_installed,
            "connector_version": self.connector_version,
            "installation_time": self.installation_time,
            "collection_start": self.collection_start,
            "collection_end": self.collection_end,
            "connector_removed": self.connector_removed,
            "removal_time": self.removal_time,
            "install_skipped": self.install_skipped,
            "install_error": self.install_error,
            "uninstall_error": self.uninstall_error,
            "session_id": self.session_id,
            "investigator_install_choice": self.investigator_install_choice,
            "investigator_removal_choice": self.investigator_removal_choice,
            "artifacts_collected": list(self.artifacts_collected),
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "ConnectorLifecycleRecord":
        return cls(
            connector_installed=bool(payload.get("connector_installed")),
            connector_version=str(payload.get("connector_version") or ""),
            installation_time=payload.get("installation_time"),
            collection_start=payload.get("collection_start"),
            collection_end=payload.get("collection_end"),
            connector_removed=payload.get("connector_removed"),
            removal_time=payload.get("removal_time"),
            install_skipped=bool(payload.get("install_skipped")),
            install_error=payload.get("install_error"),
            uninstall_error=payload.get("uninstall_error"),
            session_id=payload.get("session_id"),
            investigator_install_choice=payload.get("investigator_install_choice"),
            investigator_removal_choice=payload.get("investigator_removal_choice"),
            artifacts_collected=list(payload.get("artifacts_collected") or []),
        )


@dataclass
class WorkflowCompletionState:
    """Tracks post-acquisition tasks required before safe uninstall."""

    evidence_transferred: bool = False
    hash_complete: bool = False
    database_registration_complete: bool = False
    parser_complete: bool = False
    timeline_complete: bool = False
    trail_complete: bool = False
    validation_complete: bool = False
    diagnostics_written: bool = False
    reports_written: bool = False
    case_finalized: bool = False
    acquisition_status: str = "pending"

    def all_complete(self) -> bool:
        return all(
            [
                self.evidence_transferred,
                self.hash_complete,
                self.database_registration_complete,
                self.parser_complete,
                self.timeline_complete,
                self.trail_complete,
                self.diagnostics_written,
                self.reports_written,
            ]
        )

    def incomplete_tasks(self) -> List[str]:
        checks = {
            "evidence_transferred": self.evidence_transferred,
            "hash_complete": self.hash_complete,
            "database_registration_complete": self.database_registration_complete,
            "parser_complete": self.parser_complete,
            "timeline_complete": self.timeline_complete,
            "trail_complete": self.trail_complete,
            "diagnostics_written": self.diagnostics_written,
            "reports_written": self.reports_written,
        }
        return [name for name, done in checks.items() if not done]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "evidence_transferred": self.evidence_transferred,
            "hash_complete": self.hash_complete,
            "database_registration_complete": self.database_registration_complete,
            "parser_complete": self.parser_complete,
            "timeline_complete": self.timeline_complete,
            "trail_complete": self.trail_complete,
            "validation_complete": self.validation_complete,
            "diagnostics_written": self.diagnostics_written,
            "reports_written": self.reports_written,
            "case_finalized": self.case_finalized,
            "acquisition_status": self.acquisition_status,
            "all_complete": self.all_complete(),
        }
