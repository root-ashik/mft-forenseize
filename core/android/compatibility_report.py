"""Compatibility report writer (Phase 10.1)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.android.acquisition_planner import AcquisitionPlan
from core.android.android_profile import AndroidProfile
from core.android.capability_matrix import evaluate_collector_support
from core.android.storage_profiles import StorageLayout


def build_compatibility_report(
    profile: AndroidProfile,
    storage: StorageLayout,
    *,
    plan: Optional[AcquisitionPlan] = None,
    enabled_stages: Optional[List[str]] = None,
    skipped_collectors: Optional[List[str]] = None,
    warnings: Optional[List[str]] = None,
    recommendations: Optional[List[str]] = None,
) -> Dict[str, Any]:
    enabled_stages = enabled_stages or []
    skipped_collectors = skipped_collectors or []
    warnings = warnings or []
    recommendations = recommendations or []

    supported: List[str] = []
    for stage in enabled_stages:
        result = evaluate_collector_support(profile, stage)
        if result["supported"]:
            supported.append(stage)
        else:
            skipped_collectors.append(stage)
            warnings.append(f"{stage}: missing {result.get('missing_capabilities')}")

    if profile.scoped_storage:
        recommendations.append(
            "Scoped storage active — live app databases are not readable via ADB. "
            "Use local backups, chat exports, or other user-accessible storage."
        )
    if profile.root_state != "ROOTED":
        recommendations.append(
            "Non-root acquisition: create local WhatsApp backups or export chats on the phone before acquisition — root is not required."
        )
    if storage.volumes and len(storage.volumes) > 1:
        recommendations.append("Multiple storage volumes detected — verify adopted/SD paths in evidence inventory.")

    coverage = 0.0
    if enabled_stages:
        coverage = round(len(supported) / len(enabled_stages) * 100, 1)

    return {
        "generated_at": datetime.now().isoformat(),
        "android_version": profile.android_version,
        "sdk": profile.sdk,
        "manufacturer": profile.manufacturer,
        "model": profile.model,
        "manufacturer_profile": profile.manufacturer_key,
        "version_profile": profile.version_key,
        "profile": profile.as_dict(),
        "storage": storage.as_dict(),
        "supported_collectors": supported,
        "skipped_collectors": sorted(set(skipped_collectors)),
        "restrictions": list({r for item in (plan.items if plan else []) for r in item.restrictions}),
        "acquisition_coverage_percent": coverage,
        "planned_files": plan.planned_files if plan else 0,
        "planned_bytes": plan.planned_bytes if plan else 0,
        "warnings": warnings,
        "recommendations": recommendations,
        "plan_item_count": len(plan.items) if plan else 0,
    }


def write_compatibility_report(device_root: Path, payload: Dict[str, Any]) -> Path:
    path = Path(device_root) / "compatibility_report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path
