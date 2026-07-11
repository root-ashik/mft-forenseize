"""Acquisition time and size estimation (Phase 7.7)."""

from __future__ import annotations

from typing import Any, Dict, Optional


# Conservative default transfer rate for USB logical acquisition (bytes/sec).
DEFAULT_BYTES_PER_SECOND = 4 * 1024 * 1024  # 4 MB/s


def estimate_acquisition(
    capability_report: Dict[str, Any],
    *,
    bytes_per_second: float = DEFAULT_BYTES_PER_SECOND,
) -> Dict[str, Any]:
    """Estimate file count, total size, and duration from a capability scan."""
    total_files = int(capability_report.get("total_estimated_files") or 0)
    total_bytes = int(capability_report.get("total_estimated_bytes") or 0)

    # Messaging targets may add files not fully reflected in storage inventory.
    for app_data in (capability_report.get("messaging") or {}).values():
        for package in (app_data.get("packages") or {}).values():
            for target in (package.get("targets") or {}).values():
                total_files += int(target.get("estimated_files") or 0)

    if total_bytes <= 0 and total_files > 0:
        total_bytes = total_files * 256 * 1024  # 256 KB average fallback

    seconds = total_bytes / bytes_per_second if bytes_per_second > 0 and total_bytes > 0 else 0
    minutes = int(seconds // 60)
    remaining_seconds = int(seconds % 60)

    return {
        "estimated_files": total_files,
        "estimated_bytes": total_bytes,
        "estimated_seconds": int(seconds),
        "estimated_duration": f"{minutes}m {remaining_seconds}s" if minutes else f"{remaining_seconds}s",
        "assumed_bytes_per_second": int(bytes_per_second),
    }
