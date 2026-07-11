"""Acquisition Quality Score and Chat Readiness (Phase 7.7)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _messaging_parser_ready(app_key: str, app_coverage: Dict[str, Any]) -> Dict[str, Any]:
    packages = app_coverage.get("packages") or {}
    primary = packages.get(app_key) or next(iter(packages.values()), {})
    if not primary.get("installed"):
        return {"ready": False, "reason": "app not installed", "recoverability": "none"}

    targets = primary.get("targets") or {}

    database_available = any(
        "database" in key.lower() and target.get("available") for key, target in targets.items()
    )
    media_available = any(
        "media" in key.lower() and target.get("available") for key, target in targets.items()
    )

    if database_available:
        return {"ready": True, "reason": None, "recoverability": "high", "media": media_available}
    if media_available:
        return {"ready": True, "reason": "database sandboxed — media only", "recoverability": "partial", "media": True}
    return {"ready": False, "reason": "no accessible chat artifacts", "recoverability": "low"}


def build_chat_readiness_report(
    capability_report: Optional[Dict[str, Any]],
    coverage_report: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Indicate parser readiness and recoverability per messaging application."""
    apps: Dict[str, Any] = {}
    messaging_coverage = (coverage_report or {}).get("messaging") or {}
    messaging_capability = (capability_report or {}).get("messaging") or {}

    for app_key in ("whatsapp", "telegram", "signal", "messenger", "instagram"):
        cap_block = messaging_capability.get(app_key, {})
        cov_block = messaging_coverage.get(app_key, {})
        readiness = _messaging_parser_ready(app_key, cap_block if cap_block else {"installed": cov_block.get("media")})

        apps[app_key] = {
            **readiness,
            "media_acquired": bool(cov_block.get("media")),
            "database_acquired": bool(cov_block.get("database")),
            "acquisition_reason": cov_block.get("reason"),
        }

    ready_count = sum(1 for item in apps.values() if item.get("ready"))
    return {
        "applications": apps,
        "ready_count": ready_count,
        "total_applications": len(apps),
        "overall_readiness": "high" if ready_count >= 3 else ("partial" if ready_count else "low"),
    }


def build_quality_score(
    *,
    coverage_report: Dict[str, Any],
    capability_report: Optional[Dict[str, Any]] = None,
    integrity_verification: Optional[Dict[str, Any]] = None,
    files_failed: int = 0,
    skip_log: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Compute a 0–100 acquisition quality score with breakdown."""
    score = 100
    breakdown: Dict[str, Any] = {}

    verified = int((integrity_verification or {}).get("verified") or 0)
    mismatched = len((integrity_verification or {}).get("mismatched") or [])
    missing = len((integrity_verification or {}).get("missing") or [])
    if mismatched or missing:
        penalty = min(30, (mismatched + missing) * 5)
        score -= penalty
        breakdown["integrity"] = {"penalty": penalty, "mismatched": mismatched, "missing": missing}
    else:
        breakdown["integrity"] = {"penalty": 0, "verified": verified}

    if files_failed:
        penalty = min(20, files_failed * 2)
        score -= penalty
        breakdown["failed_files"] = {"penalty": penalty, "count": files_failed}

    skip_count = len(skip_log or [])
    if skip_count:
        penalty = min(15, skip_count)
        score -= penalty
        breakdown["skipped_artifacts"] = {"penalty": penalty, "count": skip_count}

    messaging = coverage_report.get("messaging") or {}
    acquired_apps = sum(1 for app in messaging.values() if isinstance(app, dict) and app.get("media"))
    if acquired_apps == 0 and any(
        (capability_report or {}).get("messaging", {}).get(k, {}).get("installed") for k in messaging
    ):
        score -= 25
        breakdown["messaging_coverage"] = {"penalty": 25, "acquired_apps": 0}
    else:
        breakdown["messaging_coverage"] = {"penalty": 0, "acquired_apps": acquired_apps}

    chat_readiness = build_chat_readiness_report(capability_report, coverage_report)
    score = max(0, min(100, score))

    return {
        "score": score,
        "grade": "A" if score >= 90 else ("B" if score >= 75 else ("C" if score >= 60 else "D")),
        "breakdown": breakdown,
        "chat_readiness": chat_readiness,
    }


def write_quality_report(device_root: Path, report: Dict[str, Any]) -> Path:
    path = device_root / "quality_score.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path
