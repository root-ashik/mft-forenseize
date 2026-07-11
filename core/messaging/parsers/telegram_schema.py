"""Telegram media type constants and optional-table metadata."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

# Telegram Android media type codes (best-effort; varies by app version).
MEDIA_TYPE_PHOTO = 1
MEDIA_TYPE_VIDEO = 2
MEDIA_TYPE_VOICE = 3
MEDIA_TYPE_DOCUMENT = 4
MEDIA_TYPE_LOCATION = 5
MEDIA_TYPE_CONTACT = 6
MEDIA_TYPE_POLL = 7
MEDIA_TYPE_STICKER = 8
MEDIA_TYPE_GIF = 9

OPTIONAL_TELEGRAM_TABLES: Tuple[str, ...] = (
    "dialogs",
    "users",
    "chats",
    "message_media",
    "message_reactions",
    "message_polls",
    "poll_options",
    "message_locations",
    "chat_participants",
    "calls",
)

MESSAGE_TABLE_ALIASES: Tuple[str, ...] = ("messages", "messages_v2")
DIALOG_TABLE_ALIASES: Tuple[str, ...] = ("dialogs", "chat_settings")
USER_TABLE_ALIASES: Tuple[str, ...] = ("users", "user_settings")
CHAT_TABLE_ALIASES: Tuple[str, ...] = ("chats",)
PARTICIPANT_TABLE_ALIASES: Tuple[str, ...] = ("chat_participants", "participants")


def map_media_type(
    media_code: Optional[int],
    *,
    mime_type: Optional[str] = None,
) -> str:
    """Map a Telegram media integer (and optional MIME) to a framework message type."""
    if media_code in (None, 0):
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
        MEDIA_TYPE_PHOTO: "image",
        MEDIA_TYPE_VIDEO: "video",
        MEDIA_TYPE_VOICE: "audio",
        MEDIA_TYPE_DOCUMENT: "document",
        MEDIA_TYPE_LOCATION: "location",
        MEDIA_TYPE_CONTACT: "contact",
        MEDIA_TYPE_POLL: "text",
        MEDIA_TYPE_STICKER: "image",
        MEDIA_TYPE_GIF: "video",
    }
    return mapping.get(int(media_code), "unknown")
