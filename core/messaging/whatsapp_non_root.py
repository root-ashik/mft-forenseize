"""Non-root WhatsApp chat acquisition guidance.

Live ``msgstore.db`` files live in app-private storage and are not readable
via standard ADB on production (non-root) devices. Chats can still be acquired
from user-accessible backups and exports created on the device.
"""

from __future__ import annotations

from typing import Tuple

WHATSAPP_NON_ROOT_CHAT_STEPS: Tuple[str, ...] = (
    "On the phone: WhatsApp → Settings → Chats → Chat backup → Back Up",
    "Save your 64-character E2E backup key (Settings → Chat backup → encrypted backup)",
    "Then run MFT-Pro acquisition again — enter the key when opening Conversations",
)

WHATSAPP_NON_ROOT_CHAT_SUMMARY = (
    "WhatsApp local backups are encrypted. After acquisition, provide your saved "
    "64-character E2E backup key to decrypt and read all chats — root is not required."
)
