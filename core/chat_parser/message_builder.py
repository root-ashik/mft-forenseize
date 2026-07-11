"""Build normalized and framework messages from WhatsApp database rows."""

from __future__ import annotations

from typing import List, Optional, Set, Tuple

from core.chat_parser.attachment_builder import AttachmentBuilder
from core.chat_parser.evidence_mapper import EvidenceMapper
from core.chat_parser.models import (
    DELETION_PRESENT,
    DELETION_UNKNOWN,
    MSG_CALL,
    MSG_CONTACT,
    MSG_LOCATION,
    MSG_TEXT,
    MSG_UNKNOWN,
    RecoveryMessage,
)
from core.chat_parser.reply_builder import ReplyBuilder
from core.messaging.models import (
    MESSAGE_TYPE_CALL,
    MESSAGE_TYPE_LOCATION,
    MESSAGE_TYPE_TEXT,
    MESSAGE_TYPE_UNKNOWN,
    Message,
    MessageCall,
    MessageLocation,
    MessageReaction,
    Participant,
)
from core.messaging.parsers.whatsapp_db_reader import (
    WhatsAppChatRow,
    WhatsAppDatabaseReader,
    WhatsAppMessageRow,
    jid_to_profile_id,
    normalize_timestamp,
)


class MessageBuilder:
    def __init__(
        self,
        attachment_builder: AttachmentBuilder,
        reply_builder: Optional[ReplyBuilder] = None,
    ) -> None:
        self.attachment_builder = attachment_builder
        self.reply_builder = reply_builder or ReplyBuilder()

    def build_pair(
        self,
        reader: WhatsAppDatabaseReader,
        row: WhatsAppMessageRow,
        chat: WhatsAppChatRow,
        *,
        source_file: Optional[str] = None,
        evidence_id: Optional[int] = None,
        acquisition_method: Optional[str] = None,
        seen_profiles: Optional[Set[str]] = None,
        participants: Optional[List[Participant]] = None,
    ) -> Tuple[RecoveryMessage, Message, List[Participant]]:
        seen_profiles = seen_profiles or set()
        participants = participants or []
        sender_profile = self._resolve_sender(reader, row, chat)

        if sender_profile and sender_profile not in seen_profiles and sender_profile != "self":
            seen_profiles.add(sender_profile)
            profile = reader.profile_for_jid(row.sender_jid)
            participants.append(
                Participant(
                    display_name=(profile.display_name if profile else None) or sender_profile,
                    phone=sender_profile if sender_profile.isdigit() else None,
                    username=profile.push_name if profile else None,
                    profile_identifier=sender_profile,
                    metadata={"jid": row.sender_jid},
                )
            )

        message_type = reader.map_message_type(row.media_wa_type, mime_type=row.media_mime_type, view_once=row.view_once)
        if row.poll_question:
            message_type = MESSAGE_TYPE_TEXT
        if row.vcard_data or row.contact_name:
            message_type = MSG_CONTACT
        if message_type == MESSAGE_TYPE_UNKNOWN:
            message_type = MESSAGE_TYPE_UNKNOWN

        body = row.media_caption or row.body
        if message_type != MESSAGE_TYPE_TEXT and not body and row.media_name:
            body = row.media_name
        if row.contact_name:
            body = row.contact_name
        if row.poll_question:
            body = row.poll_question

        external_id = f"wa-msg-{row.message_id}"
        reply_id = self.reply_builder.external_reply_id(reader, row.quote_row_id)
        recovery_attachments = self.attachment_builder.build_recovery_attachment(row)
        framework_attachments = self.attachment_builder.build_framework_attachment(row)
        location = self._map_location(row)
        if location:
            message_type = MESSAGE_TYPE_LOCATION

        call = None
        if message_type == MESSAGE_TYPE_CALL:
            call = MessageCall(
                call_type="video" if row.media_wa_type == 20 else "voice",
                call_direction="outgoing" if row.from_me else "incoming",
                participant_external_id=sender_profile,
                started_time=normalize_timestamp(row.timestamp_raw),
                metadata={"status": row.status},
            )

        reactions = [
            MessageReaction(
                reaction=r.reaction,
                participant_external_id=jid_to_profile_id(r.reactor_jid),
                reacted_time=normalize_timestamp(r.timestamp_raw),
                metadata={"reactor_jid": r.reactor_jid},
            )
            for r in reader.reactions_for_message(row.message_id)
        ]

        eid = evidence_id
        sha = None
        if recovery_attachments and recovery_attachments[0].evidence_id:
            eid = recovery_attachments[0].evidence_id
            sha = recovery_attachments[0].sha256

        recovery = RecoveryMessage(
            id=external_id,
            conversation=chat.jid,
            sender="self" if row.from_me else sender_profile,
            receiver=sender_profile if row.from_me else "self",
            timestamp=normalize_timestamp(row.timestamp_raw),
            body=body,
            status=DELETION_PRESENT,
            message_type=message_type,
            reply_to_id=reply_id,
            forwarded=row.forwarded,
            evidence_id=eid,
            source_file=source_file,
            sha256=sha,
            acquisition_method=acquisition_method,
            original_artifact=source_file,
            attachments=recovery_attachments,
            metadata=self._message_metadata(row),
        )

        framework = Message(
            external_message_id=external_id,
            timestamp_utc=recovery.timestamp,
            message_type=message_type,
            sender_external_id="self" if row.from_me else sender_profile,
            receiver_external_id=sender_profile if row.from_me else "self",
            body=body,
            reply_to_external_id=reply_id,
            forwarded=row.forwarded,
            edited=row.edited,
            evidence_id=eid,
            attachments=framework_attachments,
            reactions=reactions,
            call=call,
            location=location,
            metadata=recovery.metadata,
        )
        return recovery, framework, participants

    @staticmethod
    def _resolve_sender(reader: WhatsAppDatabaseReader, row: WhatsAppMessageRow, chat: WhatsAppChatRow) -> Optional[str]:
        if row.from_me:
            return "self"
        if row.sender_jid:
            return jid_to_profile_id(row.sender_jid) or row.sender_jid
        return jid_to_profile_id(chat.jid)

    @staticmethod
    def _map_location(row: WhatsAppMessageRow) -> Optional[MessageLocation]:
        if row.latitude is None or row.longitude is None:
            return None
        return MessageLocation(
            latitude=float(row.latitude),
            longitude=float(row.longitude),
            address=row.address or row.place_name,
            accuracy=float(row.location_accuracy) if row.location_accuracy is not None else None,
            metadata={"place_name": row.place_name},
        )

    @staticmethod
    def _message_metadata(row: WhatsAppMessageRow) -> dict:
        return {
            "from_me": row.from_me,
            "status": row.status,
            "media_wa_type": row.media_wa_type,
            "timeline_event_type": "message_sent" if row.from_me else "message_received",
            "starred": row.starred,
            "forwarded": row.forwarded,
            "view_once": row.view_once,
            "deletion_indicator": DELETION_UNKNOWN if row.ephemeral else DELETION_PRESENT,
        }
