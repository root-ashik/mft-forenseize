"""Classify messaging artifacts into source types and quality scores."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional

# Source type constants (Phase 8.1.5 taxonomy)
SOURCE_LIVE_DATABASE = "live_database"
SOURCE_SQLITE = "sqlite"
SOURCE_WAL = "wal"
SOURCE_SHM = "shm"
SOURCE_ENCRYPTED_BACKUP = "encrypted_backup"
SOURCE_BACKUP = "backup"
SOURCE_EXPORT = "export"
SOURCE_MEDIA = "media"
SOURCE_PREFERENCES = "preferences"
SOURCE_LOGS = "logs"
SOURCE_CACHE = "cache"
SOURCE_TEMPORARY = "temporary"
SOURCE_METADATA = "metadata"

SOURCE_QUALITY: Dict[str, float] = {
    SOURCE_LIVE_DATABASE: 100.0,
    SOURCE_SQLITE: 90.0,
    SOURCE_WAL: 98.0,  # applied as bundle modifier with sqlite
    SOURCE_SHM: 95.0,
    SOURCE_ENCRYPTED_BACKUP: 15.0,  # present but not parser-ready
    SOURCE_BACKUP: 70.0,
    SOURCE_EXPORT: 75.0,
    SOURCE_MEDIA: 30.0,
    SOURCE_PREFERENCES: 10.0,
    SOURCE_LOGS: 10.0,
    SOURCE_CACHE: 5.0,
    SOURCE_TEMPORARY: 5.0,
    SOURCE_METADATA: 10.0,
}

# Combined SQLite + WAL quality when both acquired
SQLITE_WAL_BUNDLE_QUALITY = 98.0


@dataclass
class ClassifiedSource:
    """One classified messaging source."""

    source_type: str
    label: str
    path: str
    remote_path: str = ""
    app_key: str = ""
    package_name: str = ""
    available: bool = False
    acquired: bool = False
    quality_percent: float = 0.0
    parser_ready: bool = False
    parser_block_reason: Optional[str] = None
    priority: int = 99
    reason: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_type": self.source_type,
            "label": self.label,
            "path": self.path,
            "remote_path": self.remote_path,
            "app_key": self.app_key,
            "package_name": self.package_name,
            "available": self.available,
            "acquired": self.acquired,
            "quality_percent": self.quality_percent,
            "parser_ready": self.parser_ready,
            "parser_block_reason": self.parser_block_reason,
            "priority": self.priority,
            "reason": self.reason,
            "metadata": self.metadata,
        }


def _is_encrypted_name(name: str) -> bool:
    lower = name.lower()
    return "crypt" in lower or lower.endswith((".crypt12", ".crypt14", ".crypt15"))


def _is_sqlite_file(name: str) -> bool:
    lower = name.lower()
    return lower.endswith((".db", ".sqlite", ".sqlite3")) or lower in {
        "threads_db2",
        "cache4.db",
        "signal.db",
        "direct.db",
        "msgstore.db",
        "wa.db",
    }


def classify_path(
    path: str,
    *,
    app_key: str = "",
    package_name: str = "",
    remote_path: str = "",
    acquired: bool = False,
    available: bool = False,
    category_hint: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> ClassifiedSource:
    """Classify a local or remote path into a source type."""
    meta = dict(metadata or {})
    name = Path(path).name
    lower = path.lower()
    source_type = SOURCE_METADATA
    label = name or path
    parser_ready = False
    block_reason: Optional[str] = None

    if _is_encrypted_name(name) or _is_encrypted_name(path):
        source_type = SOURCE_ENCRYPTED_BACKUP
        block_reason = "Encrypted backup — decryption not assumed"
    elif name.endswith("-wal") or category_hint == "wal":
        source_type = SOURCE_WAL
        parser_ready = acquired and Path(path).exists()
    elif name.endswith("-shm") or category_hint == "shm":
        source_type = SOURCE_SHM
        parser_ready = acquired and Path(path).exists()
    elif category_hint == "export" or "/export" in lower or lower.endswith((".txt", ".json")) and "chat" in lower:
        source_type = SOURCE_EXPORT
        parser_ready = acquired and Path(path).exists()
    elif category_hint == "media" or any(
        token in lower for token in ("_images", "_video", "_media", "/media/", "voice notes", "documents")
    ):
        source_type = SOURCE_MEDIA
        block_reason = "Media does not produce conversations directly"
    elif category_hint == "preferences" or "shared_prefs" in lower:
        source_type = SOURCE_PREFERENCES
        block_reason = "Preferences are supplemental metadata only"
    elif category_hint == "logs" or "/logs" in lower:
        source_type = SOURCE_LOGS
        block_reason = "Logs are supplemental metadata only"
    elif category_hint == "cache" or "/cache" in lower:
        source_type = SOURCE_CACHE
        block_reason = "Cache is supplemental only"
    elif category_hint == "backups" or "backup" in lower:
        source_type = SOURCE_BACKUP
        block_reason = "Backup import workflow required before parsing"
    elif _is_sqlite_file(name):
        if "/data/data/" in (remote_path or path) and not acquired:
            source_type = SOURCE_LIVE_DATABASE
            block_reason = "Live database not acquired — sandbox restricted"
        else:
            source_type = SOURCE_SQLITE
            parser_ready = acquired and Path(path).exists()
            if acquired and not _looks_like_sqlite(path):
                parser_ready = False
                block_reason = "File is not plaintext SQLite"
    elif category_hint == "databases":
        source_type = SOURCE_LIVE_DATABASE if not acquired else SOURCE_SQLITE
        if not acquired:
            block_reason = "Database not acquired"

    quality = SOURCE_QUALITY.get(source_type, 10.0)
    if source_type == SOURCE_ENCRYPTED_BACKUP:
        quality = SOURCE_QUALITY[SOURCE_ENCRYPTED_BACKUP]

    reason = block_reason or ("Acquired" if acquired else "Not discovered during acquisition")

    return ClassifiedSource(
        source_type=source_type,
        label=label,
        path=path,
        remote_path=remote_path,
        app_key=app_key,
        package_name=package_name,
        available=available or acquired,
        acquired=acquired,
        quality_percent=quality,
        parser_ready=parser_ready,
        parser_block_reason=block_reason,
        reason=reason,
        metadata=meta,
    )


def classify_discovery_candidate(candidate: Dict[str, Any]) -> ClassifiedSource:
    """Classify a probed discovery candidate (may be inaccessible)."""
    category = candidate.get("category") or ""
    remote = candidate.get("remote_path") or ""
    accessible = bool(candidate.get("accessible"))
    filename = remote.rsplit("/", 1)[-1] if remote else ""

    category_hint = category
    if category == "databases":
        category_hint = "databases"
    elif category in {"wal", "shm", "journal"}:
        category_hint = category

    classified = classify_path(
        remote,
        app_key=candidate.get("app_key") or "",
        package_name=candidate.get("package_name") or "",
        remote_path=remote,
        acquired=False,
        available=accessible,
        category_hint=category_hint,
        metadata=candidate.get("metadata") or {},
    )
    classified.label = candidate.get("label") or classified.label

    if not accessible:
        reason = candidate.get("reason_unavailable") or "Not available"
        classified.reason = reason
        classified.parser_ready = False
        if "sandbox" in reason.lower():
            classified.parser_block_reason = "Sandbox restricted — live database not accessible via ADB"
        elif classified.source_type == SOURCE_ENCRYPTED_BACKUP:
            classified.parser_block_reason = "Encrypted backup — decryption not assumed"
    elif accessible and classified.source_type in {SOURCE_SQLITE, SOURCE_LIVE_DATABASE}:
        classified.parser_ready = False
        classified.parser_block_reason = "Discovered on device but not yet acquired"
        classified.reason = "Available on device — pending acquisition"

    return classified


def _looks_like_sqlite(path: str) -> bool:
    file_path = Path(path)
    if not file_path.exists() or not file_path.is_file():
        return False
    try:
        header = file_path.read_bytes()[:16]
        return header.startswith(b"SQLite format 3")
    except OSError:
        return False


def bundle_sqlite_quality(has_sqlite: bool, has_wal: bool) -> float:
    """Return combined quality when SQLite and WAL are both acquired."""
    if has_sqlite and has_wal:
        return SQLITE_WAL_BUNDLE_QUALITY
    if has_sqlite:
        return SOURCE_QUALITY[SOURCE_SQLITE]
    return 0.0
