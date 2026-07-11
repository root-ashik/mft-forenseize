"""Acquisition queue builder (Phase 7.7).

Builds an ordered work queue from capability scan results and investigation type
before streaming acquisition begins.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.acquisition.investigation_types import resolve_investigation_type


def build_acquisition_queue(
    capability_report: Dict[str, Any],
    *,
    investigation_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Return a structured queue of stages and artifact targets to acquire."""
    investigation = resolve_investigation_type(
        investigation_type or capability_report.get("investigation_type")
    )
    items: List[Dict[str, Any]] = []

    for stage in investigation.stages:
        stage_entry: Dict[str, Any] = {
            "stage": stage,
            "priority": len(items),
            "targets": [],
            "estimated_files": 0,
            "estimated_bytes": 0,
        }

        app_key = stage.replace("_media", "")
        if stage.endswith("_media") and app_key in (capability_report.get("messaging") or {}):
            app_block = capability_report["messaging"][app_key]
            package_block = (app_block.get("packages") or {}).get(app_key) or {}
            for target_key, target in (package_block.get("targets") or {}).items():
                if target.get("available"):
                    stage_entry["targets"].append(
                        {
                            "key": target_key,
                            "label": target.get("label"),
                            "estimated_files": target.get("estimated_files", 0),
                        }
                    )
                    stage_entry["estimated_files"] += int(target.get("estimated_files") or 0)

        items.append(stage_entry)

    total_files = sum(item["estimated_files"] for item in items)
    total_bytes = int(capability_report.get("total_estimated_bytes") or 0)

    return {
        "investigation_type": investigation.key,
        "items": items,
        "total_estimated_files": total_files or int(capability_report.get("total_estimated_files") or 0),
        "total_estimated_bytes": total_bytes,
        "stage_count": len(items),
    }
