"""Smart acquisition scheduler (Phase 8.3 / 8.3.1).

Determines which collectors run for each investigation type and enforces
messaging-before-browser ordering when browser collectors are enabled.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from core.acquisition.investigation_types import (
    DEFAULT_INVESTIGATION_TYPE,
    resolve_investigation_type,
)
from core.acquisition.profiles import STAGE_CATALOG, STAGE_ORDER, resolve_stages

# Collectors disabled for chat-focused investigations.
BROWSER_STAGE_NAMES: Tuple[str, ...] = ("browser_artifacts",)

CHAT_INVESTIGATION_DISABLED_STAGES: Tuple[str, ...] = (
    "browser_artifacts",
    "system_artifacts",
    "file_system_inventory",
    "documents",
    "music",
    "device_information",
    "installed_apps",
)

# Explicit whitelist for Chat Investigation (Phase 8.3.1).
CHAT_INVESTIGATION_ENABLED_STAGES: Tuple[str, ...] = (
    "contacts",
    "whatsapp_media",
    "telegram_media",
    "signal_media",
    "messenger_media",
    "instagram_media",
    "media_files",
    "downloads",
)

# Messaging collectors run before browser/system when enabled.
MESSAGING_STAGE_NAMES: Tuple[str, ...] = (
    "whatsapp_media",
    "telegram_media",
    "signal_media",
    "messenger_media",
    "instagram_media",
)


@dataclass(frozen=True)
class ScheduledStage:
    name: str
    label: str
    enabled: bool
    reason: str = ""


@dataclass
class AcquisitionSchedule:
    investigation_type: str
    stages: List[ScheduledStage] = field(default_factory=list)
    disabled_collectors: List[str] = field(default_factory=list)

    @property
    def enabled_stage_names(self) -> List[str]:
        return [stage.name for stage in self.stages if stage.enabled]

    def as_dict(self) -> Dict[str, object]:
        return {
            "investigation_type": self.investigation_type,
            "enabled_stages": self.enabled_stage_names,
            "disabled_collectors": list(self.disabled_collectors),
            "stages": [
                {"name": s.name, "label": s.label, "enabled": s.enabled, "reason": s.reason}
                for s in self.stages
            ],
        }


class AcquisitionScheduler:
    """Resolve investigation-aware collector schedules."""

    def __init__(self, investigation_type: Optional[str] = None, profile: Optional[str] = None) -> None:
        self.investigation_type = investigation_type or DEFAULT_INVESTIGATION_TYPE
        self.profile = profile

    def build(
        self,
        custom_stages: Optional[Sequence[str]] = None,
        capability_report: Optional[Dict[str, object]] = None,
    ) -> AcquisitionSchedule:
        from core.acquisition.stage_resolver import resolve_planned_stages

        investigation = resolve_investigation_type(self.investigation_type)
        if custom_stages:
            enabled_names, skipped_dynamic = resolve_planned_stages(
                investigation.key,
                capability_report if isinstance(capability_report, dict) else None,
                custom_stages=custom_stages,
            )
        elif investigation.key == "chat_investigation":
            enabled_names, skipped_dynamic = resolve_planned_stages(
                investigation.key,
                capability_report if isinstance(capability_report, dict) else None,
            )
        elif self.profile and self.profile != "custom":
            enabled_names = [stage.name for stage in resolve_stages(self.profile)]
            skipped_dynamic = []
        else:
            enabled_names, skipped_dynamic = resolve_planned_stages(
                investigation.key,
                capability_report if isinstance(capability_report, dict) else None,
            )

        disabled = self._disabled_for_investigation(investigation.key)
        ordered = self._order_stages(enabled_names, disabled)

        stages: List[ScheduledStage] = []
        for name in ordered:
            label = STAGE_CATALOG[name].label if name in STAGE_CATALOG else name.replace("_", " ").title()
            if name in disabled:
                stages.append(
                    ScheduledStage(
                        name=name,
                        label=label,
                        enabled=False,
                        reason=f"disabled for {investigation.label}",
                    )
                )
                continue
            if name in skipped_dynamic:
                stages.append(
                    ScheduledStage(
                        name=name,
                        label=label,
                        enabled=False,
                        reason="app not installed",
                    )
                )
                continue
            stages.append(ScheduledStage(name=name, label=label, enabled=True))
        return AcquisitionSchedule(
            investigation_type=investigation.key,
            stages=stages,
            disabled_collectors=sorted(set(disabled) | set(skipped_dynamic)),
        )

    @staticmethod
    def _disabled_for_investigation(investigation_key: str) -> set:
        if investigation_key == "chat_investigation":
            return set(CHAT_INVESTIGATION_DISABLED_STAGES) | set(BROWSER_STAGE_NAMES)
        return set()

    @staticmethod
    def _order_stages(raw_names: Sequence[str], disabled: set) -> List[str]:
        """Canonical pipeline order with messaging before browser/system."""
        enabled = [name for name in STAGE_ORDER if name in raw_names and name not in disabled]
        extras = [name for name in raw_names if name not in STAGE_ORDER and name not in disabled]
        messaging = [name for name in MESSAGING_STAGE_NAMES if name in enabled]
        non_messaging = [name for name in enabled if name not in MESSAGING_STAGE_NAMES]
        browser = [name for name in non_messaging if name in BROWSER_STAGE_NAMES]
        rest = [name for name in non_messaging if name not in BROWSER_STAGE_NAMES]
        ordered = []
        for group in (messaging, rest, browser):
            for name in group:
                if name not in ordered:
                    ordered.append(name)
        for name in extras:
            if name not in ordered:
                ordered.append(name)
        return ordered

