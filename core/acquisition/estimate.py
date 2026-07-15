"""Acquisition time and size estimation (Phase 7.7 / 10.1.2)."""

from __future__ import annotations

from typing import Any, Dict, Optional


DEFAULT_BYTES_PER_SECOND = 4 * 1024 * 1024  # 4 MB/s


def _inventory_totals(capability_report: Dict[str, Any]) -> tuple[int, int, bool]:
    """Return (files, bytes, has_inventory_data)."""
    inventory = capability_report.get("storage_inventory") or {}
    total_files = int(inventory.get("total_estimated_files") or capability_report.get("total_estimated_files") or 0)
    total_bytes = int(inventory.get("total_estimated_bytes") or capability_report.get("total_estimated_bytes") or 0)
    has_data = bool(inventory.get("entries")) or total_files > 0 or total_bytes > 0

    for app_data in (capability_report.get("messaging") or {}).values():
        for package in (app_data.get("packages") or {}).values():
            for target in (package.get("targets") or {}).values():
                total_files += int(target.get("estimated_files") or 0)

    accessible_entries = [
        entry for entry in (inventory.get("entries") or []) if entry.get("accessible")
    ]
    if total_files <= 0 and accessible_entries:
        non_empty = [
            entry
            for entry in accessible_entries
            if int(entry.get("estimated_bytes") or 0) > 0 or entry.get("path")
        ]
        if non_empty:
            total_files = max(len(non_empty), 1)
            has_data = True

    if total_bytes <= 0 and accessible_entries:
        total_bytes = sum(int(entry.get("estimated_bytes") or 0) for entry in accessible_entries)

    installed_apps = sum(
        1
        for app_data in (capability_report.get("messaging") or {}).values()
        if app_data.get("installed")
    )
    if total_files <= 0 and installed_apps > 0:
        total_files = installed_apps
        has_data = True

    return total_files, total_bytes, has_data


def estimate_acquisition(
    capability_report: Dict[str, Any],
    *,
    bytes_per_second: float = DEFAULT_BYTES_PER_SECOND,
) -> Dict[str, Any]:
    """Estimate file count, total size, and duration from capability / inventory data."""
    total_files, total_bytes, has_inventory = _inventory_totals(capability_report)

    if not has_inventory or (total_files <= 0 and total_bytes <= 0):
        return {
            "estimated_files": 0,
            "estimated_bytes": total_bytes,
            "estimated_seconds": 0,
            "estimated_duration": "Pending inventory",
            "estimated_files_display": "Pending inventory",
            "assumed_bytes_per_second": int(bytes_per_second),
            "estimate_confidence": "low",
            "inventory_pending": True,
        }

    if total_bytes <= 0 and total_files > 0:
        return {
            "estimated_files": total_files,
            "estimated_bytes": 0,
            "estimated_seconds": 0,
            "estimated_duration": "Unknown",
            "estimated_files_display": f"{total_files:,}",
            "assumed_bytes_per_second": int(bytes_per_second),
            "estimate_confidence": "medium",
            "inventory_pending": False,
        }

    seconds = total_bytes / bytes_per_second if bytes_per_second > 0 else 0
    minutes = int(seconds // 60)
    remaining_seconds = int(seconds % 60)

    return {
        "estimated_files": total_files,
        "estimated_bytes": total_bytes,
        "estimated_seconds": int(seconds),
        "estimated_duration": f"{minutes}m {remaining_seconds}s" if minutes else f"{remaining_seconds}s",
        "estimated_files_display": f"{total_files:,}",
        "assumed_bytes_per_second": int(bytes_per_second),
        "estimate_confidence": "high" if total_bytes > 0 else "medium",
        "inventory_pending": False,
    }
