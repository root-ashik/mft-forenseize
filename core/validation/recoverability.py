"""Chat recoverability analysis (Phase 7.8).

Values are derived from capability_report, coverage_report, quality_score,
and parser output counts — never guessed.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.validation.models import ChatRecoverability

APP_DISPLAY = {
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "signal": "Signal",
    "messenger": "Messenger",
    "instagram": "Instagram",
}


def _workflow(
    database_available: bool,
    backup_available: bool,
    media_available: bool,
    parser_ready: bool,
    reason: str,
) -> str:
    reason_lower = (reason or "").lower()
    if parser_ready:
        return "Parse Conversations"
    if database_available:
        return "Run Messaging Parser"
    if backup_available and ("encrypt" in reason_lower or not database_available):
        return "Restore Workspace"
    if media_available:
        return "Media-Only Review"
    return "Re-acquire or Root Plugin (Phase 8)"


def build_chat_recoverability(
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
    quality_score: Optional[Dict[str, Any]],
    parser_counts: Dict[str, Dict[str, int]],
) -> List[ChatRecoverability]:
    """Build per-app chat recoverability from stored reports and DB counts."""
    cap_messaging = (capability_report or {}).get("messaging") or {}
    cov_messaging = (coverage_report or {}).get("messaging") or {}
    chat_readiness = (quality_score or {}).get("chat_readiness") or {}
    readiness_apps = chat_readiness.get("applications") or chat_readiness.get("apps") or {}

    results: List[ChatRecoverability] = []

    for app_key, display in APP_DISPLAY.items():
        cap_block = cap_messaging.get(app_key, {})
        cov_block = cov_messaging.get(app_key, {})
        readiness = readiness_apps.get(app_key, {})
        counts = parser_counts.get(app_key, {})

        packages = cap_block.get("packages") or {}
        primary = packages.get(app_key) or next(iter(packages.values()), {})
        targets = primary.get("targets") or {}

        database_cap = any(
            "database" in key.lower() and target.get("available")
            for key, target in targets.items()
        )
        backup_cap = any(
            "backup" in key.lower() and target.get("available")
            for key, target in targets.items()
        )
        media_cap = any(
            "media" in key.lower() and target.get("available")
            for key, target in targets.items()
        )

        database_available = bool(cov_block.get("database")) or database_cap
        backup_available = backup_cap or bool(cov_block.get("backup"))
        media_available = bool(cov_block.get("media")) or media_cap

        conversation_count = counts.get("conversations", 0)
        message_count = counts.get("messages", 0)
        parser_ready = conversation_count > 0 or message_count > 0 or bool(readiness.get("ready"))

        reason = (
            cov_block.get("reason")
            or readiness.get("reason")
            or cap_block.get("reason")
            or ""
        )
        recoverability = readiness.get("recoverability") or "unknown"
        if recoverability == "unknown":
            if parser_ready:
                recoverability = "high"
            elif database_available or backup_available:
                recoverability = "high" if database_available else "partial"
            elif media_available:
                recoverability = "partial"
            else:
                recoverability = "low"

        results.append(
            ChatRecoverability(
                app_key=app_key,
                display_name=display,
                database_available=database_available,
                backup_available=backup_available,
                media_available=media_available,
                parser_ready=parser_ready,
                reason=reason or "no capability or coverage reason recorded",
                recoverability=recoverability,
                recommended_workflow=_workflow(
                    database_available, backup_available, media_available, parser_ready, reason
                ),
            )
        )

    return results
