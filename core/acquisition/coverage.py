"""Post-acquisition coverage report (Phase 7.6).

Builds ``coverage_report.json`` summarizing what was acquired vs what
could not be reached (sandbox, permission denied, collector failure).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _stage_status(results: Dict[str, Any], stage_name: str) -> Dict[str, Any]:
    result = results.get(stage_name, {})
    if not isinstance(result, dict):
        return {"acquired": False, "reason": "collector failed"}
    status = result.get("status")
    if status == "success":
        return {"acquired": True, "reason": None}
    if status == "error":
        return {"acquired": False, "reason": result.get("error") or "collector failed"}
    return {"acquired": False, "reason": "not attempted"}


def _count_category(evidence_index: List[Dict[str, Any]], category: str) -> int:
    return sum(1 for item in evidence_index if (item.get("category") or "").lower() == category.lower())


def _messaging_status(messaging_result: Dict[str, Any], app_key: str) -> Dict[str, Any]:
    app_result = messaging_result.get(app_key, {}) if isinstance(messaging_result, dict) else {}
    if not isinstance(app_result, dict):
        return {"media": False, "database": False, "reason": "collector failed"}
    if app_result.get("error"):
        reason = app_result.get("error")
        if "sandbox" in str(reason).lower() or "permission" in str(reason).lower():
            return {"media": False, "database": False, "reason": "Android sandbox"}
        return {"media": False, "database": False, "reason": reason}
    sources = int(app_result.get("sources_processed") or 0)
    messages = int(app_result.get("new_messages") or app_result.get("new_artifacts") or 0)
    return {
        "media": sources > 0 or messages > 0,
        "database": messages > 0,
        "preferences": sources > 0,
        "logs": sources > 0,
        "reason": None if sources > 0 else "database unavailable",
    }


def _messaging_app_coverage(
    stage_results: Dict[str, Any],
    messaging_result: Dict[str, Any],
    app_key: str,
    stage_name: str,
) -> Dict[str, Any]:
    media_stage = _stage_status(stage_results, stage_name)
    parsed = _messaging_status(messaging_result, app_key)
    return {
        "media": media_stage.get("acquired") or parsed.get("media"),
        "database": parsed.get("database"),
        "preferences": parsed.get("preferences"),
        "logs": parsed.get("logs"),
        "reason": parsed.get("reason") or media_stage.get("reason"),
    }


def build_coverage_report(
    *,
    case_number: str,
    device_uid: str,
    stage_results: Dict[str, Any],
    evidence_index: List[Dict[str, Any]],
    messaging_result: Optional[Dict[str, Any]] = None,
    browser_result: Optional[Dict[str, Any]] = None,
    system_result: Optional[Dict[str, Any]] = None,
    discovery_inventory: Optional[Dict[str, Any]] = None,
    skip_log: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Return a structured coverage report for dashboard display."""
    images = _count_category(evidence_index, "Images")
    videos = _count_category(evidence_index, "Videos")
    documents = _count_category(evidence_index, "Documents")

    browser_parsed = isinstance(browser_result, dict) and any(
        isinstance(v, dict) and int(v.get("sources_processed") or 0) > 0 for v in browser_result.values() if isinstance(v, dict)
    )
    system_parsed = isinstance(system_result, dict) and any(
        isinstance(v, dict) and int(v.get("sources_processed") or 0) > 0 for v in system_result.values() if isinstance(v, dict)
    )

    report: Dict[str, Any] = {
        "case_number": case_number,
        "device_uid": device_uid,
        "artifacts": {
            "images": {"acquired_count": images, **_stage_status(stage_results, "media_files")},
            "videos": {"acquired_count": videos, **_stage_status(stage_results, "media_files")},
            "documents": {"acquired_count": documents, **_stage_status(stage_results, "documents")},
            "downloads": {"acquired_count": _count_category(evidence_index, "Downloads"), **_stage_status(stage_results, "downloads")},
            "applications": _stage_status(stage_results, "installed_apps"),
            "browser_history": {"acquired": browser_parsed, "reason": None if browser_parsed else "not parsed"},
            "browser_downloads": {"acquired": browser_parsed, "reason": None if browser_parsed else "not parsed"},
            "wifi": {"acquired": system_parsed, "reason": None if system_parsed else "not parsed"},
            "bluetooth": {"acquired": system_parsed, "reason": None if system_parsed else "not parsed"},
            "sim": {"acquired": system_parsed, "reason": None if system_parsed else "not parsed"},
            "accounts": {"acquired": system_parsed, "reason": None if system_parsed else "not parsed"},
            "media_metadata": {"acquired": system_parsed, "reason": None if system_parsed else "not parsed"},
        },
        "messaging": {
            "whatsapp": _messaging_app_coverage(stage_results, messaging_result or {}, "whatsapp", "whatsapp_media"),
            "telegram": _messaging_app_coverage(stage_results, messaging_result or {}, "telegram", "telegram_media"),
            "signal": _messaging_app_coverage(stage_results, messaging_result or {}, "signal", "signal_media"),
            "messenger": _messaging_app_coverage(stage_results, messaging_result or {}, "messenger", "messenger_media"),
            "instagram": _messaging_app_coverage(stage_results, messaging_result or {}, "instagram", "instagram_media"),
        },
        "discovery_summary": {
            "total_estimated_files": (discovery_inventory or {}).get("total_estimated_files", 0),
            "total_estimated_bytes": (discovery_inventory or {}).get("total_estimated_bytes", 0),
            "inaccessible_paths": [
                entry["path"]
                for entry in (discovery_inventory or {}).get("entries", [])
                if not entry.get("accessible")
            ],
        },
        "skip_log": skip_log or [],
    }
    return report


def write_coverage_report(device_root: Path, report: Dict[str, Any]) -> Path:
    path = device_root / "coverage_report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path
