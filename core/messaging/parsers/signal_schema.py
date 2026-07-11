"""Signal message type constants and optional-table metadata."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

TYPE_TEXT = 10485780
TYPE_AUDIO = 2
TYPE_VIDEO = 3
TYPE_IMAGE = 4
TYPE_LOCATION = 5
TYPE_CONTACT = 6
TYPE_CALL = 22
TYPE_STICKER = 23

OPTIONAL_SIGNAL_TABLES: Tuple[str, ...] = (
    "thread",
    "recipient",
    "attachment",
    "message_reactions",
    "message_locations",
    "group_membership",
    "calls",
)

THREAD_TABLE_ALIASES: Tuple[str, ...] = ("thread", "threads")
MESSAGE_TABLE_ALIASES: Tuple[str, ...] = ("message", "sms", "messages")
RECIPIENT_TABLE_ALIASES: Tuple[str, ...] = ("recipient", "recipients")
PARTICIPANT_TABLE_ALIASES: Tuple[str, ...] = ("group_membership", "group_members", "participants")


def map_message_type(
    type_code: Optional[int],
    *,
    mime_type: Optional[str] = None,
) -> str:
    """Map a Signal message type integer to a framework message type."""
    if type_code in (None, 0, TYPE_TEXT):
        if mime_type:
            lowered = mime_type.lower()
            if lowered.startswith("image/"):
                return "image"
            if lowered.startswith("video/"):
                return "video"
            if lowered.startswith("audio/"):
                return "audio"
            if lowered.startswith("application/"):
                return "document"
        return "text"

    mapping: Dict[int, str] = {
        TYPE_AUDIO: "audio",
        TYPE_VIDEO: "video",
        TYPE_IMAGE: "image",
        TYPE_LOCATION: "location",
        TYPE_CONTACT: "contact",
        TYPE_CALL: "call",
        TYPE_STICKER: "image",
    }
    return mapping.get(int(type_code), "unknown")
