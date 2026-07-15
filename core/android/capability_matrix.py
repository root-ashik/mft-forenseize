"""Collector capability matrix by Android profile (Phase 10.1)."""

from __future__ import annotations

from typing import Dict, List, Tuple

from core.android.android_profile import AndroidProfile

# Collector stage -> required ADB capability
COLLECTOR_REQUIREMENTS: Dict[str, Tuple[str, ...]] = {
    "device_information": ("shell",),
    "installed_apps": ("shell", "packages"),
    "contacts": ("shell",),
    "whatsapp_media": ("shell", "storage"),
    "telegram_media": ("shell", "storage"),
    "signal_media": ("shell", "storage"),
    "messenger_media": ("shell", "storage"),
    "instagram_media": ("shell", "storage"),
    "media_files": ("shell", "storage"),
    "downloads": ("shell", "storage"),
    "documents": ("shell", "storage"),
    "music": ("shell", "storage"),
    "browser_artifacts": ("shell", "storage"),
    "system_artifacts": ("shell",),
    "full_device_storage": ("shell", "storage"),
    "deleted_file_recovery": ("shell", "storage"),
    "file_system_inventory": ("shell", "storage"),
}

ALL_COLLECTORS: Tuple[str, ...] = tuple(COLLECTOR_REQUIREMENTS.keys())


def evaluate_collector_support(profile: AndroidProfile, collector: str) -> Dict[str, object]:
    """Return whether a collector is supported and why."""
    requirements = COLLECTOR_REQUIREMENTS.get(collector, ("shell",))
    missing = [req for req in requirements if not profile.adb_capabilities.get(req, False)]
    supported = len(missing) == 0
    restrictions: List[str] = []
    if collector.endswith("_media") and profile.scoped_storage:
        restrictions.append("scoped_storage_may_limit_sandbox_paths")
    if profile.root_state != "ROOTED" and collector in {"browser_artifacts", "system_artifacts"}:
        restrictions.append("sandbox_paths_likely_blocked")
    return {
        "collector": collector,
        "supported": supported,
        "missing_capabilities": missing,
        "restrictions": restrictions,
        "method": "adb_pull" if supported else "skipped",
    }


def supported_collectors(profile: AndroidProfile, candidates: List[str]) -> Dict[str, Dict[str, object]]:
    return {name: evaluate_collector_support(profile, name) for name in candidates}
