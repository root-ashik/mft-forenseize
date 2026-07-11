"""Analytics for recovered WhatsApp conversations."""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.messaging.analytics import MessagingAnalytics


class ChatRecoveryAnalytics:
    """Conversation summary, counts, and coverage metrics."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self._analytics = MessagingAnalytics(db_path)

    def summary(
        self,
        case_number: str,
        device_uid: Optional[str] = None,
        *,
        app_key: str = "whatsapp",
    ) -> Dict[str, Any]:
        base = self._analytics.summary(case_number, device_uid)
        messages = base.get("messages_per_day") or []
        media = base.get("media_counts") or {}
        attachments = base.get("attachment_statistics") or {}
        return {
            "app_key": app_key,
            "conversation_summary": {
                "top_contacts": base.get("top_contacts") or [],
                "most_active_conversations": base.get("most_active_conversations") or [],
            },
            "message_counts": {
                "messages_per_day": messages,
                "messages_per_hour": base.get("messages_per_hour") or [],
            },
            "participants": base.get("top_contacts") or [],
            "media_counts": media,
            "attachment_types": attachments,
            "timeline_coverage": {
                "timeline_event_count": base.get("timeline_event_count"),
            },
            "evidence_coverage": attachments,
        }
