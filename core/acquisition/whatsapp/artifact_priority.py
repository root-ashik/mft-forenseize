"""WhatsApp artifact acquisition priority (Phase 5.2)."""

from __future__ import annotations

from typing import Dict

#: Default priority by artifact type (higher = processed first).
TYPE_PRIORITY: Dict[str, int] = {
    "sqlite_database": 100,
    "wal_file": 99,
    "shm_file": 98,
    "preferences": 95,
    "contact_database": 90,
    "encrypted_backup": 80,
    "exported_chat": 85,
    "media_directory": 70,
    "backup_directory": 80,
    "logs": 40,
    "cache": 30,
    "temporary": 20,
}

#: Media subfolder name hints for refined priority inside ``media_directory``.
MEDIA_NAME_PRIORITY: Dict[str, int] = {
    "voice note": 60,
    "voice notes": 60,
    "document": 55,
    "documents": 55,
    "profile photo": 50,
    "profile photos": 50,
    "status": 45,
    ".statuses": 45,
    "log": 40,
    "logs": 40,
    "cache": 30,
    "temp": 20,
    "temporary": 20,
}


def resolve_priority(artifact_type: str, artifact_name: str = "") -> int:
    """Return queue priority for an artifact type and optional display name."""
    if artifact_type == "media_directory":
        lowered = (artifact_name or "").lower()
        for hint, priority in MEDIA_NAME_PRIORITY.items():
            if hint in lowered:
                return priority
    return TYPE_PRIORITY.get(artifact_type, 25)
