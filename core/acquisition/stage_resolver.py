"""Resolve acquisition stages dynamically from capability scan results."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.acquisition.investigation_types import resolve_investigation_type
from core.acquisition.profiles import STAGE_ORDER
from core.acquisition.scheduler import (
    CHAT_INVESTIGATION_DISABLED_STAGES,
    CHAT_INVESTIGATION_ENABLED_STAGES,
    MESSAGING_STAGE_NAMES,
)


def _messaging_app_installed(capability_report: Dict[str, Any], app_key: str) -> bool:
    messaging = capability_report.get("messaging") or {}
    app_block = messaging.get(app_key) or {}
    if "installed" in app_block:
        return bool(app_block.get("installed"))
    packages = app_block.get("packages") or {}
    primary = packages.get(app_key) or next(iter(packages.values()), {})
    return bool(primary.get("installed"))


def filter_stages_by_capability(
    stages: Sequence[str],
    capability_report: Optional[Dict[str, Any]],
) -> Tuple[List[str], List[str]]:
    """Drop messaging collectors when the app is not installed."""
    if not capability_report:
        return list(stages), []

    enabled: List[str] = []
    skipped: List[str] = []
    for stage in stages:
        if stage.endswith("_media"):
            app_key = stage.replace("_media", "")
            if app_key in {name.replace("_media", "") for name in MESSAGING_STAGE_NAMES}:
                if not _messaging_app_installed(capability_report, app_key):
                    skipped.append(stage)
                    continue
        enabled.append(stage)
    return enabled, skipped


def resolve_planned_stages(
    investigation_type: str,
    capability_report: Optional[Dict[str, Any]] = None,
    *,
    custom_stages: Optional[Sequence[str]] = None,
) -> Tuple[List[str], List[str]]:
    """Return investigation stages filtered by installed apps and investigation rules."""
    investigation = resolve_investigation_type(investigation_type)
    if custom_stages:
        raw = list(custom_stages)
    elif investigation.key == "chat_investigation":
        raw = list(CHAT_INVESTIGATION_ENABLED_STAGES)
    else:
        raw = list(investigation.stages)

    disabled = set()
    if investigation.key == "chat_investigation":
        disabled = set(CHAT_INVESTIGATION_DISABLED_STAGES)

    ordered = [name for name in STAGE_ORDER if name in raw and name not in disabled]
    extras = [name for name in raw if name not in STAGE_ORDER and name not in disabled]
    for name in extras:
        if name not in ordered:
            ordered.append(name)

    return filter_stages_by_capability(ordered, capability_report)
