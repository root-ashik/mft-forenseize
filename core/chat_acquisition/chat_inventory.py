"""Build human-readable chat inventory summaries."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


CATEGORY_LABELS = {
    "media": "Media",
    "databases": "Live DB",
    "wal": "WAL",
    "shm": "SHM",
    "backups": "Backups",
    "preferences": "Preferences",
    "logs": "Logs",
    "legacy": "Legacy Folders",
}


def _aggregate_by_category(sources: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    buckets: Dict[str, Dict[str, Any]] = {}
    for source in sources:
        category = source.get("category") or "other"
        bucket = buckets.setdefault(
            category,
            {"accessible_paths": 0, "total_files": 0, "restricted": False, "missing": True, "reasons": set()},
        )
        if source.get("accessible"):
            bucket["accessible_paths"] += 1
            bucket["total_files"] += int(source.get("estimated_files") or 0)
            bucket["missing"] = False
        reason = source.get("reason_unavailable") or ""
        if "Sandbox" in reason or "sandbox" in reason.lower():
            bucket["restricted"] = True
        if reason:
            bucket["reasons"].add(reason)
    return buckets


def _status_for_bucket(bucket: Dict[str, Any]) -> str:
    if bucket.get("accessible_paths", 0) > 0:
        return "Found"
    if bucket.get("restricted"):
        return "Restricted"
    if bucket.get("missing"):
        return "Missing"
    return "Unknown"


def build_chat_inventory(
    discovery: Dict[str, Any],
    *,
    app_display_name: str = "WhatsApp",
) -> Dict[str, Any]:
    """Summarize discovery into investigator-facing inventory rows."""
    sources = discovery.get("sources") or []
    packages = discovery.get("packages") or {}
    primary = packages.get("whatsapp") or next(iter(packages.values()), {})
    installed = primary.get("installed", False)

    buckets = _aggregate_by_category(sources)
    categories: Dict[str, Any] = {}

    for key, label in CATEGORY_LABELS.items():
        bucket = buckets.get(key, {"accessible_paths": 0, "total_files": 0, "restricted": False, "missing": True, "reasons": set()})
        status = _status_for_bucket(bucket)
        entry: Dict[str, Any] = {"status": status}
        if status == "Found":
            if key == "media":
                entry["count"] = bucket["total_files"]
                entry["summary"] = f"{bucket['total_files']} files"
            elif key == "backups":
                entry["count"] = bucket["accessible_paths"]
                entry["summary"] = str(bucket["accessible_paths"])
            else:
                entry["summary"] = "Found"
        elif status == "Restricted":
            entry["reason"] = "Sandbox restricted"
        elif status == "Missing":
            entry["reason"] = "Not found on device"
        categories[label] = entry

    accessible = sum(1 for s in sources if s.get("accessible"))
    total = len(sources) or 1
    recoverability = round((accessible / total) * 100)

    return {
        "generated_at": datetime.now().isoformat(),
        "app": app_display_name,
        "installed": "YES" if installed else "NO",
        "categories": categories,
        "recoverability_percent": recoverability,
        "accessible_sources": accessible,
        "total_candidates_probed": len(sources),
        "packages": packages,
    }


def write_chat_inventory(device_root: Path, inventory: Dict[str, Any]) -> Path:
    path = device_root / "chat_inventory.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(inventory, handle, indent=2)
    return path
