"""WhatsApp artifact queue builder (Phase 5.2)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from core.acquisition.shell_utils import (
    FAILURE_MISSING,
    FAILURE_PERMISSION_DENIED,
    FAILURE_SANDBOX_RESTRICTED,
)
from core.acquisition.whatsapp.artifact_priority import resolve_priority

CHECKPOINT_FILENAME = "whatsapp_acquisition_checkpoint.json"

STATUS_PENDING = "pending"

# Terminal statuses written after processing.
STATUS_ACQUIRED = "Acquired"
STATUS_SKIPPED = "Skipped"
STATUS_MISSING = "Missing"
STATUS_SANDBOX_RESTRICTED = "Sandbox Restricted"
STATUS_PERMISSION_DENIED = "Permission Denied"
STATUS_HASH_FAILED = "Hash Failed"
STATUS_DUPLICATE = "Duplicate"
STATUS_CORRUPTED = "Corrupted"
STATUS_UNSUPPORTED = "Unsupported"


@dataclass
class QueueItem:
    """One artifact scheduled for acquisition."""

    artifact_id: str
    artifact_type: str
    application: str
    path: str
    priority: int
    estimated_size: int = 0
    status: str = STATUS_PENDING
    reason: str = ""
    parser_ready: bool = False
    recoverability: str = "unknown"
    artifact_name: str = ""
    package_name: str = ""
    app_key: str = ""
    exists: bool = False
    accessible: bool = False
    destination_path: str = ""
    evidence_id: Optional[int] = None
    sha256: str = ""
    acquired_at: str = ""
    files_acquired: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def artifact_id_for(app_key: str, path: str, artifact_type: str) -> str:
    digest = hashlib.sha256(f"{app_key}:{path}:{artifact_type}".encode("utf-8")).hexdigest()
    return digest[:16]


def infer_parser_ready(artifact_type: str, artifact_name: str, status: str) -> bool:
    if status != STATUS_ACQUIRED:
        return False
    if artifact_type in {"encrypted_backup", "backup_directory"}:
        return False
    if artifact_type in {"sqlite_database", "wal_file", "shm_file", "contact_database"}:
        return True
    if artifact_type == "media_directory":
        return "database" in artifact_name.lower()
    return False


def infer_recoverability(status: str, artifact_type: str) -> str:
    if status == STATUS_ACQUIRED:
        if artifact_type in {"sqlite_database", "wal_file", "shm_file", "contact_database"}:
            return "high"
        if artifact_type in {"media_directory", "encrypted_backup", "backup_directory"}:
            return "partial"
        return "partial"
    if status in {STATUS_MISSING, STATUS_SKIPPED}:
        return "low"
    if status in {STATUS_SANDBOX_RESTRICTED, STATUS_PERMISSION_DENIED}:
        return "partial" if artifact_type == "media_directory" else "low"
    return "none"


def map_discovery_notes_to_status(exists: bool, accessible: bool, notes: str) -> str:
    if notes == "package not installed":
        return STATUS_SKIPPED
    if notes == FAILURE_SANDBOX_RESTRICTED:
        return STATUS_SANDBOX_RESTRICTED
    if notes == FAILURE_PERMISSION_DENIED:
        return STATUS_PERMISSION_DENIED
    if notes == FAILURE_MISSING or not exists:
        return STATUS_MISSING
    if not accessible:
        return STATUS_UNSUPPORTED
    return STATUS_PENDING


def build_queue_from_discovery(discovery_report: Dict[str, Any]) -> List[QueueItem]:
    """Convert a Phase 5.1 discovery report into a prioritized queue."""
    items: List[QueueItem] = []
    seen_paths: Set[str] = set()

    packages = discovery_report.get("packages") or {}
    for package_block in packages.values():
        app_key = package_block.get("app_key") or "whatsapp"
        display_name = package_block.get("display_name") or app_key.title()
        package_name = package_block.get("package_name") or ""
        for artifact in package_block.get("artifacts") or []:
            path = artifact.get("path") or ""
            artifact_type = artifact.get("artifact_type") or "unknown"
            if not path or path in seen_paths:
                continue
            seen_paths.add(path)
            exists = bool(artifact.get("exists"))
            accessible = bool(artifact.get("accessible"))
            notes = artifact.get("notes") or ""
            initial_status = map_discovery_notes_to_status(exists, accessible, notes)
            item = QueueItem(
                artifact_id=artifact_id_for(app_key, path, artifact_type),
                artifact_type=artifact_type,
                application=display_name,
                path=path,
                priority=resolve_priority(artifact_type, artifact.get("artifact_name") or ""),
                estimated_size=int(artifact.get("size") or 0),
                status=initial_status,
                reason=notes if initial_status != STATUS_PENDING else "",
                parser_ready=False,
                recoverability=infer_recoverability(initial_status, artifact_type),
                artifact_name=artifact.get("artifact_name") or "",
                package_name=package_name,
                app_key=app_key,
                exists=exists,
                accessible=accessible,
            )
            items.append(item)

    items.sort(key=lambda item: (-item.priority, item.path))
    return items


def load_checkpoint(device_root: Path) -> Dict[str, Any]:
    path = device_root / CHECKPOINT_FILENAME
    if not path.exists():
        return {"completed": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"completed": {}}


def save_checkpoint(device_root: Path, checkpoint: Dict[str, Any]) -> None:
    path = device_root / CHECKPOINT_FILENAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(checkpoint, indent=2), encoding="utf-8")
