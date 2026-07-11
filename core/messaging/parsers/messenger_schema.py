"""Facebook Messenger media type constants and table aliases."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

TYPE_TEXT = 0
TYPE_IMAGE = 1
TYPE_VIDEO = 2
TYPE_AUDIO = 3
TYPE_STICKER = 4
TYPE_GIF = 5
TYPE_LOCATION = 6
TYPE_CONTACT = 7
TYPE_CALL = 8
TYPE_FILE = 9

THREAD_TABLE_ALIASES: Tuple[str, ...] = ("threads", "thread")
MESSAGE_TABLE_ALIASES: Tuple[str, ...] = ("messages", "message")
PARTICIPANT_TABLE_ALIASES: Tuple[str, ...] = ("participants", "thread_participants", "members")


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
        TYPE_STICKER: "image",
        TYPE_GIF: "video",
        TYPE_LOCATION: "location",
        TYPE_CONTACT: "contact",
        TYPE_CALL: "call",
        TYPE_FILE: "document",
    }
    return mapping.get(int(type_code), "unknown")
