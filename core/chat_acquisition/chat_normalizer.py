"""Normalize WhatsApp sources into a parser-agnostic internal format."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


SOURCE_TYPE_LIVE_DATABASE = "live_database"
SOURCE_TYPE_BACKUP = "backup"
SOURCE_TYPE_ENCRYPTED_BACKUP = "encrypted_backup"
SOURCE_TYPE_EXPORT = "exported_chat"
SOURCE_TYPE_MEDIA = "media"
SOURCE_TYPE_PREFERENCES = "preferences"
SOURCE_TYPE_METADATA = "metadata"
SOURCE_TYPE_LOGS = "logs"
SOURCE_TYPE_FUTURE = "future_source"


@dataclass
class NormalizedChatSource:
    """Unified representation consumed by parsers regardless of origin."""

    source_type: str
    path: str
    origin: str
    label: str = ""
    evidence_id: Optional[int] = None
    package_name: str = "com.whatsapp"
    app_key: str = "whatsapp"
    metadata: Dict[str, Any] = field(default_factory=dict)
    parser_ready: bool = False
    parser_block_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_type": self.source_type,
            "path": self.path,
            "origin": self.origin,
            "label": self.label,
            "evidence_id": self.evidence_id,
            "package_name": self.package_name,
            "app_key": self.app_key,
            "metadata": self.metadata,
            "parser_ready": self.parser_ready,
            "parser_block_reason": self.parser_block_reason,
        }


def _match_evidence(path: str, evidence_index: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    normalized = str(Path(path).resolve()) if Path(path).exists() else path
    for entry in evidence_index:
        dest = entry.get("path") or entry.get("destination_path") or ""
        if not dest:
            continue
        if normalized.endswith(dest.replace("\\", "/")) or dest in normalized:
            return entry
        source = entry.get("source_path") or ""
        if source and source in path:
            return entry
    return None


def _infer_source_type(category: str, remote_path: str, metadata: Dict[str, Any]) -> str:
    lower = remote_path.lower()
    if category == "media":
        return SOURCE_TYPE_MEDIA
    if category == "preferences":
        return SOURCE_TYPE_PREFERENCES
    if category == "logs":
        return SOURCE_TYPE_LOGS
    if category == "backups":
        if "crypt" in lower:
            return SOURCE_TYPE_ENCRYPTED_BACKUP
        return SOURCE_TYPE_BACKUP
    if category in {"wal", "shm", "journal"}:
        return SOURCE_TYPE_LIVE_DATABASE
    if category == "databases" or "msgstore" in lower or lower.endswith(".db"):
        if "crypt" in lower:
            return SOURCE_TYPE_ENCRYPTED_BACKUP
        return SOURCE_TYPE_LIVE_DATABASE
    if metadata.get("legacy"):
        return SOURCE_TYPE_METADATA
    return SOURCE_TYPE_METADATA


def _parser_readiness(source_type: str, path: str) -> tuple[bool, Optional[str]]:
    if source_type == SOURCE_TYPE_ENCRYPTED_BACKUP:
        return False, "Encrypted backup requires decryption before parsing"
    if source_type == SOURCE_TYPE_LIVE_DATABASE:
        if Path(path).exists() and path.endswith((".db", ".sqlite", ".sqlite3")):
            return True, None
        if not Path(path).exists():
            return False, "Database not yet acquired"
        return True, None
    if source_type == SOURCE_TYPE_MEDIA:
        return False, "Media folder does not produce conversations directly"
    if source_type in {SOURCE_TYPE_PREFERENCES, SOURCE_TYPE_METADATA, SOURCE_TYPE_LOGS}:
        return False, "Metadata source — supplemental only"
    if source_type == SOURCE_TYPE_BACKUP:
        return False, "Backup import workflow required"
    return False, "Unsupported source type"


def normalize_whatsapp_sources(
    discovery: Dict[str, Any],
    evidence_index: Optional[List[Dict[str, Any]]] = None,
    *,
    acquired_paths: Optional[List[str]] = None,
) -> List[NormalizedChatSource]:
    """Map discovered/acquired artifacts into unified parser input descriptors."""
    evidence_index = evidence_index or []
    acquired_set = {str(Path(p)) for p in (acquired_paths or [])}
    normalized: List[NormalizedChatSource] = []

    for source in discovery.get("sources") or []:
        if not source.get("accessible") and source.get("remote_path") not in acquired_set:
            continue
        remote = source.get("remote_path") or ""
        local_path = remote
        for acquired in acquired_set:
            if remote in acquired or Path(acquired).name in remote:
                local_path = acquired
                break

        source_type = _infer_source_type(source.get("category") or "", remote, source.get("metadata") or {})
        evidence = _match_evidence(local_path, evidence_index)
        ready, block = _parser_readiness(source_type, local_path)

        normalized.append(
            NormalizedChatSource(
                source_type=source_type,
                path=local_path,
                origin="device_acquisition",
                label=source.get("label") or source_type,
                evidence_id=evidence.get("evidence_id") if evidence else None,
                package_name=source.get("package_name") or "com.whatsapp",
                app_key=source.get("app_key") or "whatsapp",
                metadata={
                    **(source.get("metadata") or {}),
                    "remote_path": remote,
                    "category": source.get("category"),
                },
                parser_ready=ready,
                parser_block_reason=block,
            )
        )

    for entry in evidence_index:
        name = Path(entry.get("path") or entry.get("filename") or "").name.lower()
        if "msgstore" in name or name.endswith(".db"):
            path = entry.get("path") or entry.get("destination_path") or ""
            normalized.append(
                NormalizedChatSource(
                    source_type=SOURCE_TYPE_LIVE_DATABASE if "crypt" not in name else SOURCE_TYPE_ENCRYPTED_BACKUP,
                    path=path,
                    origin="evidence_index",
                    label=name,
                    evidence_id=entry.get("evidence_id"),
                    metadata={"sha256": entry.get("sha256"), "source_path": entry.get("source_path")},
                    parser_ready="crypt" not in name,
                    parser_block_reason="Encrypted" if "crypt" in name else None,
                )
            )
    return normalized
