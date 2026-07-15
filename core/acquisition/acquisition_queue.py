"""Acquisition queue builder (Phase 7.7 / 10.1.2)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.acquisition.investigation_types import resolve_investigation_type
from core.acquisition.stage_resolver import resolve_planned_stages


def build_acquisition_queue(
    capability_report: Dict[str, Any],
    *,
    investigation_type: Optional[str] = None,
    discovery_inventory: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return a structured queue from capability scan and discovery inventory."""
    inv_type = investigation_type or capability_report.get("investigation_type")
    investigation = resolve_investigation_type(inv_type)
    enabled_stages, skipped_stages = resolve_planned_stages(
        investigation.key,
        capability_report,
        custom_stages=capability_report.get("planned_stages"),
    )

    items: List[Dict[str, Any]] = []
    inventory = discovery_inventory or capability_report.get("storage_inventory") or {}

    for stage in enabled_stages:
        stage_entry: Dict[str, Any] = {
            "stage": stage,
            "priority": len(items),
            "targets": [],
            "estimated_files": 0,
            "estimated_bytes": 0,
            "status": "planned",
        }

        app_key = stage.replace("_media", "")
        if stage.endswith("_media"):
            app_block = (capability_report.get("messaging") or {}).get(app_key) or {}
            if not app_block.get("installed"):
                stage_entry["status"] = "skipped"
                stage_entry["skip_reason"] = "app not installed"
                items.append(stage_entry)
                continue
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
        else:
            hints = {
                "downloads": ("Download",),
                "documents": ("Documents",),
                "music": ("Music",),
                "media_files": ("DCIM", "Pictures", "Movies"),
            }.get(stage, ())
            for entry in inventory.get("entries") or []:
                if not entry.get("accessible"):
                    continue
                path = str(entry.get("path") or "")
                if hints and any(f"/{hint}" in path or path.endswith(hint) for hint in hints):
                    stage_entry["estimated_files"] += int(entry.get("estimated_files") or 0)
                    stage_entry["estimated_bytes"] += int(entry.get("estimated_bytes") or 0)
                    stage_entry["targets"].append({"path": path})

        items.append(stage_entry)

    total_files = sum(item["estimated_files"] for item in items if item.get("status") != "skipped")
    total_bytes = sum(item["estimated_bytes"] for item in items if item.get("status") != "skipped")
    if total_files <= 0:
        total_files = int(inventory.get("total_estimated_files") or capability_report.get("total_estimated_files") or 0)
    if total_bytes <= 0:
        total_bytes = int(inventory.get("total_estimated_bytes") or capability_report.get("total_estimated_bytes") or 0)

    return {
        "investigation_type": investigation.key,
        "items": items,
        "skipped_stages": skipped_stages,
        "total_estimated_files": total_files,
        "total_estimated_bytes": total_bytes,
        "stage_count": len([item for item in items if item.get("status") != "skipped"]),
    }
