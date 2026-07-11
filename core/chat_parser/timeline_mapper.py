"""Map recovery events to Timeline Engine events."""

from __future__ import annotations

from typing import List

from core.messaging.models import Message
from core.messaging.parser_base import ParsedTimelineEvent
from core.messaging.parsers.whatsapp_db_reader import WhatsAppChatRow, WhatsAppMessageRow, normalize_timestamp


class TimelineMapper:
    APP_KEY = "whatsapp"

    def events_for_message(self, row: WhatsAppMessageRow, message: Message) -> List[ParsedTimelineEvent]:
        events: List[ParsedTimelineEvent] = []
        external_id = message.external_message_id or f"wa-msg-{row.message_id}"
        body = (message.body or "")[:120]
        base_type = message.metadata.get("timeline_event_type") if message.metadata else None
        if not base_type:
            base_type = "message_sent" if row.from_me else "message_received"

        events.append(
            ParsedTimelineEvent(
                event_type=base_type,
                title="Message sent" if row.from_me else "Message received",
                description=body,
                event_timestamp_utc=message.timestamp_utc,
                dedup_key=f"chat_parser:whatsapp:{base_type}:{external_id}",
                evidence_id=message.evidence_id,
                metadata={"external_message_id": external_id, "app_key": self.APP_KEY},
            )
        )

        if row.forwarded:
            events.append(
                ParsedTimelineEvent(
                    event_type="message_forwarded",
                    title="Message forwarded",
                    description=body,
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"chat_parser:whatsapp:forwarded:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.APP_KEY},
                )
            )

        if message.reply_to_external_id:
            events.append(
                ParsedTimelineEvent(
                    event_type="message_reply",
                    title="Reply sent" if row.from_me else "Reply received",
                    description=body,
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"chat_parser:whatsapp:reply:{external_id}",
                    metadata={
                        "external_message_id": external_id,
                        "reply_to": message.reply_to_external_id,
                        "app_key": self.APP_KEY,
                    },
                )
            )

        if message.attachments:
            events.append(
                ParsedTimelineEvent(
                    event_type="attachment_added",
                    title="Attachment added",
                    description=message.attachments[0].filename,
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"chat_parser:whatsapp:attachment:{external_id}",
                    evidence_id=message.attachments[0].evidence_id,
                    metadata={"external_message_id": external_id, "app_key": self.APP_KEY},
                )
            )

        if row.edited:
            events.append(
                ParsedTimelineEvent(
                    event_type="message_edited",
                    title="Message edited",
                    description=body,
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"chat_parser:whatsapp:edited:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.APP_KEY},
                )
            )
        return events

    def events_for_group(self, chat: WhatsAppChatRow) -> List[ParsedTimelineEvent]:
        if not chat.created_timestamp or not chat.is_group:
            return []
        return [
            ParsedTimelineEvent(
                event_type="group_created",
                title=f"Group created: {chat.subject or chat.jid}",
                event_timestamp_utc=normalize_timestamp(chat.created_timestamp),
                dedup_key=f"chat_parser:whatsapp:group_created:{chat.jid}",
                metadata={"conversation_jid": chat.jid, "app_key": self.APP_KEY},
            )
        ]

    def events_for_participant(self, group_jid: str, participant_jid: str, *, joined: bool, timestamp: str) -> ParsedTimelineEvent:
        event_type = "participant_joined" if joined else "participant_left"
        return ParsedTimelineEvent(
            event_type=event_type,
            title="Participant joined" if joined else "Participant left",
            description=participant_jid,
            event_timestamp_utc=timestamp,
            dedup_key=f"chat_parser:whatsapp:{event_type}:{group_jid}:{participant_jid}",
            metadata={"conversation_jid": group_jid, "app_key": self.APP_KEY},
        )
