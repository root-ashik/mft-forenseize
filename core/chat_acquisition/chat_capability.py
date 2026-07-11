"""Chat capability scoring and recommendations."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def _score_found(categories: Dict[str, Any], label: str) -> float:
    entry = categories.get(label) or {}
    status = entry.get("status", "")
    if status == "Found":
        return 100.0
    if status == "Restricted":
        return 25.0
    return 0.0


def build_chat_capability(
    inventory: Dict[str, Any],
    *,
    manifest: Optional[Dict[str, Any]] = None,
    parser_result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute readiness scores and investigator recommendations."""
    categories = inventory.get("categories") or {}
    recoverability = float(inventory.get("recoverability_percent") or 0)

    db_score = _score_found(categories, "Live DB")
    wal_score = _score_found(categories, "WAL")
    media_score = _score_found(categories, "Media")
    backup_score = _score_found(categories, "Backups")

    acquisition_score = round((media_score * 0.35 + backup_score * 0.25 + db_score * 0.25 + wal_score * 0.15), 1)
    recovery_score = round(recoverability, 1)
    chat_readiness = round((recovery_score * 0.4 + acquisition_score * 0.6), 1)

    parser_score = 0.0
    conversation_score = 0.0
    evidence_score = 0.0

    if manifest:
        artifacts = manifest.get("artifacts") or []
        acquired = sum(1 for a in artifacts if a.get("status") == "acquired")
        hashed = sum(1 for a in artifacts if a.get("hash_status") == "verified")
        evidence_score = round((hashed / max(len(artifacts), 1)) * 100, 1) if artifacts else 0.0

    if parser_result:
        messages = int(parser_result.get("new_messages") or 0)
        sources = int(parser_result.get("sources_processed") or 0)
        if sources > 0:
            parser_score = 100.0 if messages > 0 else 50.0
        conversation_score = min(100.0, messages / 10) if messages else 0.0

    recommendations: List[str] = []
    if categories.get("Live DB", {}).get("status") == "Restricted":
        recommendations.append("Live database is sandbox-restricted — consider Root Plugin or Forensic Agent (future Phase 8)")
    if categories.get("Backups", {}).get("status") == "Found":
        recommendations.append("Backup artifacts detected — Restore Workspace import recommended when available")
    if categories.get("Media", {}).get("status") == "Found" and db_score < 50:
        recommendations.append("Media-only review available; chat reconstruction may be partial without database")
    if parser_score >= 100:
        recommendations.append("Review Conversations viewer for reconstructed threads")
    elif acquisition_score >= 50:
        recommendations.append("Run WhatsApp parser after acquisition completes")
    if not recommendations:
        recommendations.append("Re-run chat discovery after device authorization or backup import")

    return {
        "chat_readiness": chat_readiness,
        "recovery_score": recovery_score,
        "acquisition_score": acquisition_score,
        "parser_score": parser_score,
        "conversation_score": conversation_score,
        "evidence_score": evidence_score,
        "recommendations": recommendations,
    }
