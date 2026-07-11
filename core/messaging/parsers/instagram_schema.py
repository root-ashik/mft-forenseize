"""Instagram Direct media type constants and table aliases."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

TYPE_TEXT = 0
TYPE_IMAGE = 1
TYPE_VIDEO = 2
TYPE_AUDIO = 3
TYPE_LOCATION = 4
TYPE_SHARED_POST = 10
TYPE_SHARED_REEL = 11
TYPE_SHARED_STORY = 12

THREAD_TABLE_ALIASES: Tuple[str, ...] = ("threads", "thread", "direct_threads")
MESSAGE_TABLE_ALIASES: Tuple[str, ...] = ("messages", "message", "direct_messages")
PARTICIPANT_TABLE_ALIASES: Tuple[str, ...] = ("participants", "thread_participants", "members")
RECIPIENT_TABLE_ALIASES: Tuple[str, ...] = ("recipients", "users")


def map_media_type(type_code: Optional[int], *, mime_type: Optional[str] = None) -> str:
    if type_code in (None, TYPE_TEXT):
        if mime_type:
            lowered = mime_type.lower()
            if lowered.startswith("image/"):
                return "image"
            if lowered.startswith("video/"):
                return "video"
            if lowered.startswith("audio/"):
                return "audio"
        return "text"
    mapping: Dict[int, str] = {
        TYPE_IMAGE: "image",
        TYPE_VIDEO: "video",
        TYPE_AUDIO: "audio",
        TYPE_LOCATION: "location",
        TYPE_SHARED_POST: "text",
        TYPE_SHARED_REEL: "video",
        TYPE_SHARED_STORY: "image",
    }
    return mapping.get(int(type_code), "unknown")


def shared_content_event_type(type_code: Optional[int]) -> Optional[str]:
    if type_code == TYPE_SHARED_POST:
        return "shared_post"
    if type_code == TYPE_SHARED_REEL:
        return "shared_reel"
    if type_code == TYPE_SHARED_STORY:
        return "shared_story"
    return None
