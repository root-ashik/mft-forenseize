"""Acquisition profile definitions.

A profile is simply a named, ordered subset of the acquisition stage
catalog. ``full_logical`` reproduces the original (Phase 1) full
9-stage pipeline exactly, so :meth:`core.extraction_manager.ExtractionManager.run_full_acquisition`
keeps its historical behavior by resolving to this profile.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class StageDefinition:
    """A single acquisition stage: its key, human label, and progress range."""

    name: str
    label: str
    start_percent: int
    end_percent: int


#: Canonical stage catalog, in pipeline order. Percent ranges match the
#: original hardcoded ``modules`` list from Phase 1's
#: ``ExtractionManager.run_full_acquisition`` so the default profile's
#: progress reporting is unchanged.
STAGE_CATALOG: Dict[str, StageDefinition] = {
    "device_information": StageDefinition("device_information", "Device Info", 10, 15),
    "installed_apps": StageDefinition("installed_apps", "Apps", 20, 25),
    "contacts": StageDefinition("contacts", "Contacts", 25, 30),
    "media_files": StageDefinition("media_files", "Media", 35, 40),
    "downloads": StageDefinition("downloads", "Downloads", 50, 55),
    "documents": StageDefinition("documents", "Documents", 65, 70),
    "music": StageDefinition("music", "Music", 80, 85),
    "whatsapp_media": StageDefinition("whatsapp_media", "WhatsApp", 90, 91),
    "telegram_media": StageDefinition("telegram_media", "Telegram", 91, 92),
    "signal_media": StageDefinition("signal_media", "Signal", 92, 93),
    "messenger_media": StageDefinition("messenger_media", "Messenger", 93, 94),
    "instagram_media": StageDefinition("instagram_media", "Instagram", 94, 95),
    "browser_artifacts": StageDefinition("browser_artifacts", "Browser Artifacts", 95, 96),
    "system_artifacts": StageDefinition("system_artifacts", "System Artifacts", 96, 97),
    "full_device_storage": StageDefinition("full_device_storage", "Full Device Storage", 97, 98),
    "deleted_file_recovery": StageDefinition("deleted_file_recovery", "Deleted Recovery", 98, 99),
    "file_system_inventory": StageDefinition("file_system_inventory", "Inventory", 99, 100),
}

#: Pipeline order used to normalize any profile's stage list, regardless
#: of the order names were supplied in (e.g. for ``custom``).
STAGE_ORDER: Tuple[str, ...] = tuple(STAGE_CATALOG.keys())

#: Fast triage: identity + low-risk metadata, no bulk file transfer.
#: ``system_artifacts`` fits here too -- every command it runs
#: (``dumpsys``/``getprop``/``df``) is a small text dump, not a file pull.
QUICK_STAGES: Tuple[str, ...] = (
    "device_information",
    "installed_apps",
    "contacts",
    "system_artifacts",
    "file_system_inventory",
)

#: Common evidentiary categories, skipping the heavier/optional app-specific pulls.
STANDARD_STAGES: Tuple[str, ...] = (
    "device_information",
    "installed_apps",
    "contacts",
    "media_files",
    "downloads",
    "documents",
    "system_artifacts",
    "file_system_inventory",
)

#: Everything -- identical to the original Phase 1 full pipeline plus
#: full-storage sweep and deleted-file recovery for multi-device testing.
FULL_LOGICAL_STAGES: Tuple[str, ...] = STAGE_ORDER

#: Maximum coverage for varied Android devices: all artifact stages plus
#: a full shared-storage pull and deleted/trash recovery pass.
FULL_DEVICE_STAGES: Tuple[str, ...] = STAGE_ORDER

PROFILES: Dict[str, Tuple[str, ...]] = {
    "quick": QUICK_STAGES,
    "standard": STANDARD_STAGES,
    "full_logical": FULL_LOGICAL_STAGES,
    "full_device": FULL_DEVICE_STAGES,
}

DEFAULT_PROFILE = "full_device"


class UnknownAcquisitionProfileError(ValueError):
    """Raised when an unrecognized profile name is requested."""


class UnknownAcquisitionStageError(ValueError):
    """Raised when a stage name (e.g. in a custom profile) is not in the catalog."""


def available_profiles() -> List[str]:
    """Return the built-in profile names (``custom`` is always available separately)."""
    return list(PROFILES.keys()) + ["custom"]


def resolve_stages(profile: str = DEFAULT_PROFILE, custom_stages: Optional[List[str]] = None) -> List[StageDefinition]:
    """Resolve a profile name (+ optional custom stage list) to ordered stage definitions.

    Stages are always returned in canonical pipeline order
    (:data:`STAGE_ORDER`), regardless of the order ``custom_stages`` was
    supplied in, and duplicates are dropped.
    """
    normalized_profile = (profile or DEFAULT_PROFILE).strip().lower()

    if normalized_profile == "custom":
        if not custom_stages:
            raise ValueError("The 'custom' profile requires at least one stage in custom_stages")
        requested_names = set(custom_stages)
    elif normalized_profile in PROFILES:
        requested_names = set(PROFILES[normalized_profile])
    else:
        raise UnknownAcquisitionProfileError(
            f"Unknown acquisition profile '{profile}'. Available profiles: {', '.join(available_profiles())}"
        )

    unknown = requested_names - set(STAGE_CATALOG)
    if unknown:
        raise UnknownAcquisitionStageError(f"Unknown acquisition stage(s): {', '.join(sorted(unknown))}")

    return [STAGE_CATALOG[name] for name in STAGE_ORDER if name in requested_names]
