"""Load source-agnostic recovery artifacts from Phase 8.1.5 and evidence index."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.chat_parser.models import RecoveryArtifact


def _capability_from_source(source: Dict[str, Any]) -> str:
    if source.get("parser_ready"):
        return "parse_conversations"
    source_type = source.get("source_type") or ""
    if source_type in {"media", "exported_chat"}:
        return "supplement_media" if source_type == "media" else "parse_export"
    if source_type == "encrypted_backup":
        return "catalog_only"
    return "metadata_only"


def artifacts_from_chat_source_report(
    device_root: Path,
    *,
    app_key: str = "whatsapp",
) -> List[RecoveryArtifact]:
    report_path = device_root / "chat_source_report.json"
    if not report_path.exists():
        return []
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    app_report = (report.get("applications") or {}).get(app_key) or {}
    artifacts: List[RecoveryArtifact] = []
    for source in app_report.get("acquired_sources") or []:
        path = source.get("path") or ""
        if not path:
            continue
        artifacts.append(
            RecoveryArtifact(
                path=path,
                evidence_id=source.get("metadata", {}).get("evidence_id"),
                sha256=source.get("metadata", {}).get("sha256"),
                acquisition_method="device_acquisition",
                original_artifact=source.get("remote_path") or source.get("path"),
                parser_ready=bool(source.get("parser_ready")),
                block_reason=source.get("parser_block_reason"),
                capability=_capability_from_source(source),
                metadata=source.get("metadata") or {},
            )
        )
    return artifacts


def artifacts_from_evidence_index(
    evidence_index: List[Dict[str, Any]],
    device_root: Path,
    *,
    app_key: str = "whatsapp",
) -> List[RecoveryArtifact]:
    """Build recovery artifacts from acquired evidence — primary input for recovery."""
    artifacts: List[RecoveryArtifact] = []
    prefixes = (f"{app_key}_", f"evidence/{app_key}")

    for entry in evidence_index:
        rel = (entry.get("path") or "").replace("\\", "/")
        if not rel:
            continue
        lower = rel.lower()
        if app_key not in lower and not any(p in lower for p in prefixes):
            if "msgstore" not in lower and "whatsapp" not in lower:
                continue

        absolute = device_root / rel
        if not absolute.exists():
            continue

        name = absolute.name.lower()
        parser_ready = False
        block_reason: Optional[str] = None
        capability = "metadata_only"

        if "crypt" in name:
            capability = "catalog_only"
            block_reason = "Encrypted backup — decryption not assumed"
        elif name.endswith((".db", "-wal", "-shm")) or name in {"threads_db2"}:
            if name.endswith(".db") or name == "msgstore.db":
                header = absolute.read_bytes()[:16] if absolute.is_file() else b""
                if header.startswith(b"SQLite format 3"):
                    parser_ready = True
                    capability = "parse_conversations"
                else:
                    block_reason = "Not plaintext SQLite"
            elif name.endswith("-wal"):
                capability = "wal_sidecar"
            else:
                capability = "shm_sidecar"
        elif name.endswith(".txt") and ("chat" in lower or "export" in lower):
            parser_ready = True
            capability = "parse_export"
        elif any(ext in name for ext in (".jpg", ".mp4", ".opus", ".webp", ".pdf", ".gif")):
            capability = "supplement_media"

        artifacts.append(
            RecoveryArtifact(
                path=str(absolute),
                evidence_id=entry.get("evidence_id"),
                sha256=entry.get("sha256") or entry.get("hash"),
                acquisition_method=entry.get("collector") or "adb_acquisition",
                original_artifact=entry.get("source_path") or rel,
                parser_ready=parser_ready,
                block_reason=block_reason,
                capability=capability,
                metadata={"relative_path": rel, "category": entry.get("category")},
            )
        )
    return artifacts


def load_recovery_artifacts(
    device_root: Path,
    evidence_index: Optional[List[Dict[str, Any]]] = None,
    *,
    app_key: str = "whatsapp",
) -> List[RecoveryArtifact]:
    """Merge evidence-index artifacts with chat source report (deduplicated by path)."""
    device_root = Path(device_root)
    index = evidence_index or []
    if not index:
        index_path = device_root / "evidence_index.json"
        if index_path.exists():
            try:
                payload = json.loads(index_path.read_text(encoding="utf-8"))
                index = payload if isinstance(payload, list) else []
            except (OSError, json.JSONDecodeError):
                index = []

    by_path: Dict[str, RecoveryArtifact] = {}
    for artifact in artifacts_from_evidence_index(index, device_root, app_key=app_key):
        by_path[artifact.path] = artifact
    for artifact in artifacts_from_chat_source_report(device_root, app_key=app_key):
        abs_path = str((device_root / artifact.path).resolve()) if not Path(artifact.path).is_absolute() else artifact.path
        if abs_path not in by_path:
            by_path[abs_path] = artifact
    return list(by_path.values())
