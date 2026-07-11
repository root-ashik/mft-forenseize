"""Merge connector exports into the case evidence set."""

from __future__ import annotations

from typing import Any, Dict, List


def merge_connector_evidence(
    connector_result: Dict[str, Any],
    evidence_index: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Record merge metadata; files are already appended during collection."""
    pulled = connector_result.get("pulled_files") or []
    merged_count = len(pulled)
    return {
        "status": "success" if merged_count else "partial",
        "merged_files": merged_count,
        "total_evidence_files": len(evidence_index),
        "session_id": connector_result.get("session_id"),
    }
