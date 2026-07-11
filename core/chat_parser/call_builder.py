"""Build call log entries from WhatsApp database."""

from __future__ import annotations

from typing import List

from core.messaging.models import MessageCall
from core.messaging.parser_base import ParsedTimelineEvent
from core.messaging.parsers.whatsapp_db_reader import WhatsAppCallRow, jid_to_profile_id, normalize_timestamp


class CallBuilder:
    APP_KEY = "whatsapp"

    def build_message_call(self, row: WhatsAppCallRow) -> MessageCall:
        return MessageCall(
            call_type="video" if row.video_call else "voice",
            call_direction="outgoing" if row.from_me else "incoming",
            duration_seconds=row.duration_seconds,
            started_time=normalize_timestamp(row.timestamp_raw),
            participant_external_id=jid_to_profile_id(row.jid) or row.jid,
            metadata={"call_id": row.call_id, "missed": row.is_missed, "answered": row.is_answered},
        )

    def build_timeline_events(self, row: WhatsAppCallRow) -> List[ParsedTimelineEvent]:
        ts = normalize_timestamp(row.timestamp_raw)
        if row.is_missed:
            event_type = "call_missed"
            title = "Missed call"
        elif row.is_answered:
            event_type = "call_ended"
            title = "Call ended"
        else:
            event_type = "call_started"
            title = "Call started"
        return [
            ParsedTimelineEvent(
                event_type=event_type,
                title=title,
                description=row.jid,
                event_timestamp_utc=ts,
                dedup_key=f"chat_parser:whatsapp:call:{row.call_id}",
                metadata={"jid": row.jid, "video": row.video_call, "app_key": self.APP_KEY},
            )
        ]
