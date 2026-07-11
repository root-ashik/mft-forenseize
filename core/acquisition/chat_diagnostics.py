"""Chat acquisition diagnostics per messaging application (Phase 7.9)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

MESSAGING_APPS = ("whatsapp", "telegram", "signal", "messenger", "instagram")

DISPLAY_NAMES = {
    "whatsapp": "WhatsApp",
    "telegram": "Telegram",
    "signal": "Signal",
    "messenger": "Messenger",
    "instagram": "Instagram",
}


def _capability_flags(app_key: str, capability_report: Optional[Dict[str, Any]]) -> Dict[str, bool]:
    cap_messaging = (capability_report or {}).get("messaging") or {}
    app_block = cap_messaging.get(app_key, {})
    packages = app_block.get("packages") or {}
    primary = packages.get(app_key) or next(iter(packages.values()), {})
    targets = primary.get("targets") or {}

    def _target_available(substr: str) -> bool:
        return any(substr in key.lower() and target.get("available") for key, target in targets.items())

    wal_shm = any(
        isinstance(target.get("sidecars"), list) and target["sidecars"]
        for key, target in targets.items()
        if "database" in key.lower()
    )

    return {
        "database_found": _target_available("database"),
        "wal_found": wal_shm or _target_available("database"),
        "shm_found": wal_shm or _target_available("database"),
        "backup_found": _target_available("backup"),
        "media_found": _target_available("media"),
    }


def _coverage_flags(app_key: str, coverage_report: Optional[Dict[str, Any]]) -> Dict[str, bool]:
    cov = (coverage_report or {}).get("messaging", {}).get(app_key, {})
    return {
        "database_acquired": bool(cov.get("database")),
        "media_acquired": bool(cov.get("media")),
        "backup_acquired": bool(cov.get("backup")),
    }


def build_chat_acquisition_diagnostics(
    *,
    capability_report: Optional[Dict[str, Any]] = None,
    coverage_report: Optional[Dict[str, Any]] = None,
    messaging_result: Optional[Dict[str, Any]] = None,
    parser_counts: Optional[Dict[str, Dict[str, int]]] = None,
    artifact_diagnostics: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Build per-app chat acquisition diagnostic report from stored data."""
    parser_counts = parser_counts or {}
    artifact_diagnostics = artifact_diagnostics or []
    results: List[Dict[str, Any]] = []

    for app_key in MESSAGING_APPS:
        cap = _capability_flags(app_key, capability_report)
        cov = _coverage_flags(app_key, coverage_report)
        parse_block = (messaging_result or {}).get(app_key, {}) if isinstance(messaging_result, dict) else {}
        counts = parser_counts.get(app_key, {})

        sources = int(parse_block.get("sources_processed") or 0)
        messages = int(parse_block.get("new_messages") or parse_block.get("new_artifacts") or 0)
        parser_executed = sources > 0 or messages > 0 or counts.get("messages", 0) > 0
        parser_result = "success" if messages > 0 or counts.get("messages", 0) > 0 else (
            "partial" if sources > 0 else "not_executed"
        )

        failure_reason = parse_block.get("error") or (coverage_report or {}).get("messaging", {}).get(app_key, {}).get("reason")
        if not failure_reason and not cap["database_found"] and not cap["media_found"]:
            failure_reason = "no accessible chat artifacts discovered"
        elif not failure_reason and cap["database_found"] and not cov["database_acquired"]:
            failure_reason = "database sandboxed or not acquired"

        if parser_result == "success":
            recommended = "Review Conversations viewer"
        elif cov["database_acquired"] or cap["database_found"]:
            recommended = "Run Messaging Parser"
        elif cap["backup_found"] or cov.get("backup_acquired"):
            recommended = "Restore Workspace"
        elif cap["media_found"] or cov["media_acquired"]:
            recommended = "Media-Only Review"
        else:
            recommended = "Re-acquire or Root Plugin (Phase 8)"

        app_artifacts = [a for a in artifact_diagnostics if app_key in (a.get("collector") or "").lower() or app_key in (a.get("application") or "").lower()]

        results.append(
            {
                "app_key": app_key,
                "display_name": DISPLAY_NAMES[app_key],
                "database_found": cap["database_found"] or cov["database_acquired"],
                "wal_found": cap["wal_found"],
                "shm_found": cap["shm_found"],
                "backup_found": cap["backup_found"],
                "media_found": cap["media_found"] or cov["media_acquired"],
                "parser_executed": parser_executed,
                "parser_result": parser_result,
                "messages_parsed": counts.get("messages", 0),
                "conversations_parsed": counts.get("conversations", 0),
                "failure_reason": failure_reason or "",
                "recommended_next_action": recommended,
                "artifact_attempts": len(app_artifacts),
                "artifact_failures": sum(1 for a in app_artifacts if a.get("acquisition_attempted") and not a.get("success")),
            }
        )

    return results
