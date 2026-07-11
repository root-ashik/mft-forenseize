"""WhatsApp msgstore schema constants and media-type mapping (Phase 5.4)."""

from __future__ import annotations

from typing import Dict, Optional

#: Tables that may appear in acquired msgstore copies (best-effort reads).
OPTIONAL_WHATSAPP_TABLES = (
    "chat",
    "jid",
    "group_participants",
    "call_log",
    "message_reactions",
    "message_reaction",
    "receipt_user",
    "message_poll",
    "message_poll_option",
    "message_vcard",
    "message_location",
    "message_media",
    "parent_group",
    "community_chat",
)

#: WhatsApp ``media_wa_type`` values (subset; unlisted types map to ``unknown``).
MEDIA_WA_TYPE_MAP: Dict[int, str] = {
    0: "text",
    1: "image",
    2: "audio",  # voice note when mime hints audio/ogg
    3: "video",
    4: "contact",
    5: "location",
    7: "system",
    8: "image",  # GIF
    9: "audio",
    10: "document",
    13: "image",  # sticker
    15: "system",
    16: "system",
    20: "call",
    42: "poll",
    66: "poll",
    90: "call",
    91: "call",
}

#: Call result codes observed in ``call_log.result`` (schema-dependent).
CALL_RESULT_MISSED = {5, 6, 8}
CALL_RESULT_ANSWERED = {0, 1, 2}


def map_media_wa_type(media_wa_type: int, *, mime_type: Optional[str] = None, view_once: bool = False) -> str:
    if view_once:
        return "image" if media_wa_type in {1, 3, 8, 13} else map_media_wa_type(media_wa_type, mime_type=mime_type)
    mapped = MEDIA_WA_TYPE_MAP.get(media_wa_type)
    if mapped:
        if media_wa_type == 2:
            return "audio"
        if media_wa_type == 8:
            return "image"
        if media_wa_type == 13:
            return "image"
        if media_wa_type in {42, 66}:
            return "text"
        return mapped
    if mime_type:
        lowered = mime_type.lower()
        if lowered.startswith("image/"):
            return "image"
        if lowered.startswith("video/"):
            return "video"
        if lowered.startswith("audio/"):
            return "audio"
    return "unknown"
