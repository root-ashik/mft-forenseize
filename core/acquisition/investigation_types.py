"""Investigation type definitions for the Intelligent Acquisition Manager (Phase 7.7)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

DEFAULT_INVESTIGATION_TYPE = "chat_investigation"


@dataclass(frozen=True)
class InvestigationType:
    key: str
    label: str
    description: str
    stages: Tuple[str, ...]
    is_default: bool = False


CHAT_INVESTIGATION_STAGES: Tuple[str, ...] = (
    "device_information",
    "installed_apps",
    "contacts",
    "whatsapp_media",
    "telegram_media",
    "signal_media",
    "messenger_media",
    "instagram_media",
    "browser_artifacts",
    "system_artifacts",
    "file_system_inventory",
)

INVESTIGATION_TYPES: Dict[str, InvestigationType] = {
    "chat_investigation": InvestigationType(
        key="chat_investigation",
        label="Chat Investigation",
        description="Messaging apps, browser context, system metadata, and chat-related artifacts.",
        stages=CHAT_INVESTIGATION_STAGES,
        is_default=True,
    ),
    "full_logical": InvestigationType(
        key="full_logical",
        label="Full Logical Acquisition",
        description="Complete logical acquisition of all supported artifact categories.",
        stages=(
            "device_information",
            "installed_apps",
            "contacts",
            "media_files",
            "downloads",
            "documents",
            "music",
            "whatsapp_media",
            "telegram_media",
            "signal_media",
            "messenger_media",
            "instagram_media",
            "browser_artifacts",
            "system_artifacts",
            "file_system_inventory",
        ),
    ),
    "standard": InvestigationType(
        key="standard",
        label="Standard Investigation",
        description="Device identity, media, downloads, documents, and system artifacts.",
        stages=(
            "device_information",
            "installed_apps",
            "contacts",
            "media_files",
            "downloads",
            "documents",
            "system_artifacts",
            "file_system_inventory",
        ),
    ),
    "quick": InvestigationType(
        key="quick",
        label="Quick Triage",
        description="Fast metadata-only triage without bulk file transfer.",
        stages=(
            "device_information",
            "installed_apps",
            "contacts",
            "system_artifacts",
            "file_system_inventory",
        ),
    ),
}


def resolve_investigation_type(key: Optional[str] = None) -> InvestigationType:
    if key and key in INVESTIGATION_TYPES:
        return INVESTIGATION_TYPES[key]
    return INVESTIGATION_TYPES[DEFAULT_INVESTIGATION_TYPE]


def list_investigation_types() -> List[InvestigationType]:
    return list(INVESTIGATION_TYPES.values())


def investigation_stages(key: Optional[str] = None) -> Tuple[str, ...]:
    return resolve_investigation_type(key).stages
