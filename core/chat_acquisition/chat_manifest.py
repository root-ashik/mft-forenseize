"""Chat manifest — every discovered artifact with status and linkage."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.chat_acquisition.chat_normalizer import NormalizedChatSource, normalize_whatsapp_sources


def _hash_status(entry: Optional[Dict[str, Any]]) -> str:
    if not entry:
        return "pending"
    if entry.get("sha256"):
        return "verified"
    return "unverified"


def build_chat_manifest(
    discovery: Dict[str, Any],
    *,
    evidence_index: Optional[List[Dict[str, Any]]] = None,
    acquisition_results: Optional[Dict[str, Any]] = None,
    normalized_sources: Optional[List[NormalizedChatSource]] = None,
    parser_result: Optional[Dict[str, Any]] = None,
    timeline_result: Optional[Dict[str, Any]] = None,
    trail_result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build manifest listing every artifact with evidence and parser linkage."""
    evidence_index = evidence_index or []
    normalized = normalized_sources or normalize_whatsapp_sources(discovery, evidence_index)
    evidence_by_path = {e.get("path"): e for e in evidence_index if e.get("path")}

    artifacts: List[Dict[str, Any]] = []
    for source in discovery.get("sources") or []:
        remote = source.get("remote_path") or ""
        matched = None
        for entry in evidence_index:
            if entry.get("source_path") == remote:
                matched = entry
                break

        status = "unavailable"
        if source.get("accessible"):
            status = "discovered"
        if matched:
            status = "acquired"
        if source.get("reason_unavailable"):
            status = "unavailable"

        norm = next((n for n in normalized if n.metadata.get("remote_path") == remote), None)
        parser_ready = bool(norm.parser_ready) if norm else False

        artifacts.append(
            {
                "category": source.get("category"),
                "label": source.get("label"),
                "remote_path": remote,
                "status": status,
                "reason_unavailable": source.get("reason_unavailable"),
                "estimated_files": source.get("estimated_files", 0),
                "evidence_id": matched.get("evidence_id") if matched else (norm.evidence_id if norm else None),
                "evidence_path": matched.get("path") if matched else None,
                "hash_status": _hash_status(matched),
                "parser_ready": parser_ready,
                "parser_block_reason": norm.parser_block_reason if norm else source.get("reason_unavailable"),
                "source_type": norm.source_type if norm else None,
                "timeline_linked": bool(timeline_result and int(timeline_result.get("new_events") or 0) > 0),
                "trail_linked": bool(trail_result and int(trail_result.get("trails_created") or trail_result.get("trails_total") or 0) > 0),
                "acquisition_source": "device_pull",
            }
        )

    for entry in evidence_index:
        path = entry.get("path") or ""
        if any(a.get("evidence_path") == path for a in artifacts):
            continue
        if "whatsapp" not in (entry.get("collector") or "").lower() and "whatsapp" not in path.lower():
            continue
        artifacts.append(
            {
                "category": entry.get("category"),
                "label": Path(path).name,
                "remote_path": entry.get("source_path"),
                "status": "acquired",
                "evidence_id": entry.get("evidence_id"),
                "evidence_path": path,
                "hash_status": _hash_status(entry),
                "parser_ready": path.endswith(".db"),
                "acquisition_source": entry.get("collector") or "whatsapp_media",
                "timeline_linked": bool(timeline_result),
                "trail_linked": bool(trail_result),
            }
        )

    return {
        "generated_at": datetime.now().isoformat(),
        "app_key": "whatsapp",
        "artifacts": artifacts,
        "normalized_sources": [n.to_dict() for n in normalized],
        "parser_result": parser_result or {},
        "acquisition_result": acquisition_results or {},
        "timeline_events": int((timeline_result or {}).get("new_events") or (parser_result or {}).get("timeline_events") or 0),
        "trails_created": int((trail_result or {}).get("trails_created") or (trail_result or {}).get("trails_total") or 0),
        "total_artifacts": len(artifacts),
        "acquired_count": sum(1 for a in artifacts if a.get("status") == "acquired"),
    }


def write_chat_manifest(device_root: Path, manifest: Dict[str, Any]) -> Path:
    path = device_root / "chat_manifest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2)
    workspace_path = device_root / "chat_workspace" / "reports" / "chat_manifest.json"
    workspace_path.parent.mkdir(parents=True, exist_ok=True)
    with workspace_path.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2)
    return path
