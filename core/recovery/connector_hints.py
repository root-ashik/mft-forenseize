"""Use Forensic Connector exports to discover extra deleted-file paths."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Set


def _collect_paths_from_payload(payload: Any, found: Set[str]) -> None:
    if isinstance(payload, dict):
        for key, value in payload.items():
            lowered = str(key).lower()
            if lowered in {"path", "file_path", "relative_path", "data", "_data", "original_path"}:
                if isinstance(value, str) and ("/" in value or "\\" in value):
                    found.add(value.replace("\\", "/"))
            if lowered in {"is_trashed", "trashed", "deleted", "is_pending", "pending"} and value in (True, 1, "1"):
                continue
            _collect_paths_from_payload(value, found)
    elif isinstance(payload, list):
        for item in payload:
            _collect_paths_from_payload(item, found)


def _looks_deleted(path: str, payload_fragment: Dict[str, Any]) -> bool:
    lowered = path.lower()
    if any(token in lowered for token in (".trash", "lost.dir", "trash", "recently_deleted", "pending")):
        return True
    for key in ("is_trashed", "trashed", "deleted", "is_pending"):
        if payload_fragment.get(key) in (True, 1, "1"):
            return True
    return False


def discover_connector_deleted_paths(evidence_root: Path) -> List[Dict[str, str]]:
    """Parse connector export JSON for deleted/trashed media paths."""
    export_root = evidence_root / "connector_exports"
    if not export_root.exists():
        return []

    hints: List[Dict[str, str]] = []
    seen: Set[str] = set()

    for json_path in sorted(export_root.rglob("*.json")):
        if json_path.name == "connector_manifest.json":
            continue
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            continue

        paths: Set[str] = set()
        _collect_paths_from_payload(payload, paths)
        for remote_path in paths:
            if remote_path in seen:
                continue
            if not remote_path.startswith(("/", "content://", "file://")):
                continue
            fragment = payload if isinstance(payload, dict) else {}
            if _looks_deleted(remote_path, fragment) or "mediastore" in json_path.name.lower():
                seen.add(remote_path)
                hints.append(
                    {
                        "remote_path": remote_path,
                        "recovery_source": "connector_mediastore",
                        "label": "Connector MediaStore Hint",
                        "manifest": str(json_path),
                    }
                )
    return hints
