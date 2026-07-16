"""Deleted-data recovery orchestration helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from core.evidence.classifier import EvidenceClassifier
from core.recovery.manifest import RecoveredFileRecord, RecoveryManifest
from core.recovery.recovery_paths import ORPHAN_EXTENSIONS, RecoveryLocation


def classify_recovery_kind(path: Path) -> str:
    kind = EvidenceClassifier.detect_file_kind(path).lower()
    mapping = {
        "image": "image",
        "video": "video",
        "audio": "audio",
        "database": "database",
        "document": "document",
        "text": "document",
        "application": "application",
    }
    return mapping.get(kind, "other")


def build_manifest_summary(manifest: RecoveryManifest) -> Dict[str, Any]:
    return {
        "total_files": manifest.total_files,
        "total_bytes": manifest.total_bytes,
        "locations_scanned": len(manifest.locations_scanned),
        "by_source": manifest.by_source,
        "by_kind": manifest.by_kind,
    }


def make_recovered_record(
    *,
    remote_path: str,
    local_path: Path,
    location: RecoveryLocation,
    sha256: Optional[str] = None,
) -> RecoveredFileRecord:
    return RecoveredFileRecord(
        filename=local_path.name,
        remote_path=remote_path,
        local_path=str(local_path),
        recovery_source=location.source_key,
        recovery_label=location.label,
        file_kind=classify_recovery_kind(local_path),
        size=local_path.stat().st_size if local_path.exists() else 0,
        sha256=sha256,
    )


def is_orphan_candidate(remote_path: str) -> bool:
    suffix = Path(remote_path).suffix.lower().lstrip(".")
    if suffix in ORPHAN_EXTENSIONS:
        return True
    lowered = remote_path.lower()
    return any(token in lowered for token in (".trash", "lost.dir", "thumbnails", "/cache/", ".tmp"))


def source_label(source_key: str) -> str:
    labels = {
        "lost_dir": "LOST.DIR",
        "trash": "Trash",
        "download_trash": "Downloads Trash",
        "thumbnails": "Thumbnails",
        "google_photos_trash": "Google Photos Trash",
        "whatsapp_trash": "WhatsApp Trash",
        "telegram_trash": "Telegram Trash",
        "telegram_cache": "Telegram Cache",
        "signal_cache": "Signal Cache",
        "messenger_cache": "Messenger Cache",
        "instagram_cache": "Instagram Cache",
        "recently_deleted": "Recently Deleted",
        "miui_trash": "MIUI Trash",
        "samsung_trash": "Samsung Trash",
        "sandbox_run_as": "App Sandbox (run-as)",
        "connector_mediastore": "Connector MediaStore",
        "orphan_scan": "Orphan / Partial Files",
    }
    return labels.get(source_key, source_key.replace("_", " ").title())
