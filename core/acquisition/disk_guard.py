"""Host disk-space checks before large acquisitions."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

# Keep at least 2 GiB free on the examiner workstation after acquisition.
MIN_HOST_RESERVE_BYTES = 2 * 1024 * 1024 * 1024
# Headroom for metadata, hashes, DB growth, and parser output.
SAFETY_MULTIPLIER = 1.2


@dataclass(frozen=True)
class DiskSpaceReport:
    ok: bool
    host_free_bytes: int
    host_total_bytes: int
    estimated_pull_bytes: int
    required_bytes: int
    message: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "host_free_bytes": self.host_free_bytes,
            "host_total_bytes": self.host_total_bytes,
            "estimated_pull_bytes": self.estimated_pull_bytes,
            "required_bytes": self.required_bytes,
            "message": self.message,
        }


def _format_bytes(value: int) -> str:
    if value >= 1024 ** 3:
        return f"{value / (1024 ** 3):.1f} GB"
    if value >= 1024 ** 2:
        return f"{value / (1024 ** 2):.1f} MB"
    return f"{value / 1024:.0f} KB"


def assess_host_disk_space(
    case_root: Path | str,
    estimated_bytes: int = 0,
    *,
    reserve_bytes: int = MIN_HOST_RESERVE_BYTES,
    multiplier: float = SAFETY_MULTIPLIER,
) -> DiskSpaceReport:
    """Return whether the case workspace has enough free disk for the planned pull."""
    root = Path(case_root)
    root.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(root)
    estimated = max(int(estimated_bytes or 0), 0)
    required = int(estimated * multiplier) + reserve_bytes
    ok = usage.free >= required
    if ok:
        message = (
            f"Host disk OK: {_format_bytes(usage.free)} free "
            f"(need ~{_format_bytes(required)} for this acquisition)."
        )
    else:
        shortfall = required - usage.free
        message = (
            f"Insufficient host disk space: {_format_bytes(usage.free)} free, "
            f"need ~{_format_bytes(required)} (short by {_format_bytes(shortfall)}). "
            "Free space or choose a smaller acquisition profile."
        )
    return DiskSpaceReport(
        ok=ok,
        host_free_bytes=usage.free,
        host_total_bytes=usage.total,
        estimated_pull_bytes=estimated,
        required_bytes=required,
        message=message,
    )


def check_host_disk_space(
    case_root: Path | str,
    discovery_inventory: Optional[Dict[str, Any]] = None,
    *,
    block_on_failure: bool = False,
) -> DiskSpaceReport:
    """Assess disk using discovery inventory totals when available."""
    estimated = 0
    if discovery_inventory:
        estimated = int(discovery_inventory.get("total_estimated_bytes") or 0)
    report = assess_host_disk_space(case_root, estimated)
    if block_on_failure and not report.ok:
        raise RuntimeError(report.message)
    return report
