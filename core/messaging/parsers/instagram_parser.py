"""Instagram Direct parser integrated with the Messaging Framework."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Set

from core.messaging.errors import ParserValidationResult
from core.messaging.models import (
    CONVERSATION_GROUP,
    CONVERSATION_PRIVATE,
    MESSAGE_TYPE_LOCATION,
    MESSAGE_TYPE_TEXT,
    MESSAGE_TYPE_UNKNOWN,
    Attachment,
    Conversation,
    ConversationMember,
    Message,
    MessageLocation,
    MessageReaction,
    Participant,
)
from core.messaging.instagram_config import DATABASE_FILENAMES, KNOWN_DATABASE_NAMES, iter_active_packages
from core.messaging.parser_base import (
    MessagingParser,
    ParsedConversation,
    ParsedMessagingData,
    ParsedTimelineEvent,
    ParserContext,
    ParserSource,
)
from core.messaging.parsers.instagram_db_reader import (
    InstagramDatabaseReader,
    InstagramMessageRow,
    InstagramThreadRow,
    is_encrypted_instagram_db,
    normalize_timestamp,
    recipient_to_external_id,
    thread_to_external_id,
    validate_instagram_database,
)
from core.messaging.parsers.instagram_schema import shared_content_event_type


class InstagramParser(MessagingParser):
    app_key = "instagram"
    display_name = "Instagram"
    package_names = tuple(pkg.package_name for pkg in iter_active_packages())

    def discover(self, context: ParserContext) -> List[ParserSource]:
        evidence_root = Path(context.evidence_root)
        sources: List[ParserSource] = []
        seen: Set[str] = set()
        for root in (evidence_root / "instagram_databases", evidence_root / "instagram_media", evidence_root):
            if not root.exists():
                continue
            for candidate in root.rglob("*.db"):
                if candidate.name.endswith(("-wal", "-shm")):
                    continue
                resolved = str(candidate.resolve())
                if resolved in seen:
                    continue
                if is_encrypted_instagram_db(candidate):
                    sources.append(ParserSource(path=resolved, description=f"Encrypted Instagram database ({candidate.name})", metadata={"encrypted": True}))
                    seen.add(resolved)
                    continue
                if candidate.name not in DATABASE_FILENAMES and candidate.name not in KNOWN_DATABASE_NAMES:
                    continue
                sources.append(ParserSource(path=resolved, description=f"Instagram database ({candidate.name})", metadata={"package": "com.instagram.android", "filename": candidate.name}))
                seen.add(resolved)
        return sources

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return self.validate_source(context, source).is_valid

    def validate_source(self, context: ParserContext, source: ParserSource) -> ParserValidationResult:
        if source.metadata.get("encrypted"):
            return ParserValidationResult.fail("Encrypted Instagram database cannot be parsed without decryption")
        return validate_instagram_database(source.path)

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedMessagingData:
        validation = self.validate_source(context, source)
        if not validation.is_valid:
            return ParsedMessagingData(warnings=validation.errors)
        parsed = ParsedMessagingData(warnings=list(validation.warnings))
        evidence_root = Path(context.evidence_root)
        with InstagramDatabaseReader(source.path) as reader:
            parsed.warnings.extend(reader.warnings)
            for thread in reader.iter_threads():
                try:
                    conv, events = self._parse_thread(context, source, reader, thread, evidence_root, parsed.warnings)
                    parsed.conversations.append(conv)
                    parsed.timeline_events.extend(events)
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse conversation {thread.thread_id}: {exc}")
        return parsed

    def _parse_thread(self, context, source, reader, thread: InstagramThreadRow, evidence_root, warnings):
        conversation_type = CONVERSATION_GROUP if thread.is_group else CONVERSATION_PRIVATE
        conversation = Conversation(
            case_number=context.case_number,
            device_uid=context.device_uid,
            app_key=self.app_key,
            external_conversation_id=thread_to_external_id(thread.thread_id),
            conversation_name=thread.title or thread_to_external_id(thread.thread_id),
            conversation_type=conversation_type,
            created_time=normalize_timestamp(thread.date),
            evidence_id=source.evidence_id,
            metadata={"thread_id": thread.thread_id, "unread_count": thread.unread_count, "schema_version": reader.schema_version},
        )
        participants: List[Participant] = []
        members: List[ConversationMember] = []
        seen: Set[str] = set()
        timeline_events: List[ParsedTimelineEvent] = []
        for row in reader.iter_participants(thread.thread_id):
            profile_id = recipient_to_external_id(row.recipient_id)
            if profile_id in seen:
                continue
            seen.add(profile_id)
            participants.append(Participant(display_name=row.display_name or row.username or profile_id, username=row.username, profile_identifier=profile_id))
            members.append(ConversationMember(role="member", joined_time=normalize_timestamp(row.joined_date) if row.joined_date else None, left_time=normalize_timestamp(row.left_date) if row.left_date else None))
            if row.joined_date:
                timeline_events.append(ParsedTimelineEvent(event_type="participant_joined", title=f"Participant joined {conversation.conversation_name}", event_timestamp_utc=normalize_timestamp(row.joined_date), dedup_key=f"messaging:instagram:participant_joined:{thread.thread_id}:{row.recipient_id}", metadata={"app_key": self.app_key}))
            if row.left_date:
                timeline_events.append(ParsedTimelineEvent(event_type="participant_left", title=f"Participant left {conversation.conversation_name}", event_timestamp_utc=normalize_timestamp(row.left_date), dedup_key=f"messaging:instagram:participant_left:{thread.thread_id}:{row.recipient_id}", metadata={"app_key": self.app_key}))
        if thread.is_group and thread.date:
            timeline_events.append(ParsedTimelineEvent(event_type="group_created", title=f"Group created: {conversation.conversation_name}", event_timestamp_utc=normalize_timestamp(thread.date), dedup_key=f"messaging:instagram:group_created:{thread.thread_id}", metadata={"app_key": self.app_key}))
        messages: List[Message] = []
        for row in reader.iter_messages_for_thread(thread):
            try:
                message, msg_events = self._map_message_row(reader, row, evidence_root, seen, participants)
                messages.append(message)
                timeline_events.extend(msg_events)
            except Exception as exc:
                warnings.append(f"Skipped corrupted message {row.message_id}: {exc}")
        return ParsedConversation(conversation=conversation, participants=participants, members=members, messages=messages), timeline_events

    def _map_message_row(self, reader, row: InstagramMessageRow, evidence_root, seen, participants):
        timeline_events: List[ParsedTimelineEvent] = []
        sender = reader.recipient_for_id(row.sender_id)
        sender_profile = recipient_to_external_id(row.sender_id) if row.sender_id else None
        if sender_profile and sender_profile not in seen:
            seen.add(sender_profile)
            participants.append(Participant(display_name=(sender.profile_name if sender else None) or sender_profile, username=sender.username if sender else None, profile_identifier=sender_profile, metadata={"avatar": sender.avatar if sender else None}))
        message_type = reader.map_message_type(row)
        if message_type not in {"text", "image", "video", "audio", "document", "location"}:
            message_type = MESSAGE_TYPE_UNKNOWN
        body = row.body or row.shared_title or row.media_name
        external_id = f"ig-msg-{row.message_id}"
        attachments = self._map_attachments(row, evidence_root)
        location = self._map_location(row)
        if location:
            message_type = MESSAGE_TYPE_LOCATION
        shared_event = shared_content_event_type(row.type_code)
        reactions = [MessageReaction(reaction=r, participant_external_id=recipient_to_external_id(rid), reacted_time=normalize_timestamp(d), metadata={"recipient_id": rid}) for rid, r, d in row.reactions]
        message = Message(
            external_message_id=external_id,
            timestamp_utc=normalize_timestamp(row.timestamp),
            message_type=message_type,
            sender_external_id="self" if row.from_me else sender_profile,
            receiver_external_id=sender_profile if row.from_me else "self",
            body=body,
            reply_to_external_id=reader.reply_external_id(row.reply_to_id),
            forwarded=False,
            edited=row.edit_timestamp is not None,
            attachments=attachments,
            reactions=reactions,
            location=location,
            metadata={"from_me": row.from_me, "read_state": row.read_state, "type_code": row.type_code, "shared_url": row.shared_url, "shared_title": row.shared_title, "timeline_event_type": "message_sent" if row.from_me else "message_received"},
        )
        if row.edit_timestamp:
            timeline_events.append(ParsedTimelineEvent(event_type="message_edited", title="Message edited", description=(body or "")[:120], event_timestamp_utc=normalize_timestamp(row.edit_timestamp), dedup_key=f"messaging:instagram:message_edited:{external_id}", metadata={"app_key": self.app_key}))
        if attachments:
            timeline_events.append(ParsedTimelineEvent(event_type="attachment_sent", title="Attachment sent" if row.from_me else "Attachment received", description=attachments[0].filename, event_timestamp_utc=message.timestamp_utc, dedup_key=f"messaging:instagram:attachment:{external_id}", metadata={"app_key": self.app_key}))
        if location:
            timeline_events.append(ParsedTimelineEvent(event_type="location_shared", title="Location shared", description=location.address, event_timestamp_utc=message.timestamp_utc, dedup_key=f"messaging:instagram:location:{external_id}", metadata={"app_key": self.app_key}))
        if shared_event:
            timeline_events.append(ParsedTimelineEvent(event_type=shared_event, title=shared_event.replace("_", " ").title(), description=row.shared_title or row.shared_url, event_timestamp_utc=message.timestamp_utc, dedup_key=f"messaging:instagram:{shared_event}:{external_id}", metadata={"app_key": self.app_key, "shared_url": row.shared_url}))
        for rid, reaction_text, reaction_date in row.reactions:
            timeline_events.append(ParsedTimelineEvent(event_type="reaction_added", title="Reaction added", description=reaction_text, event_timestamp_utc=normalize_timestamp(reaction_date or row.timestamp), dedup_key=f"messaging:instagram:reaction:{external_id}:{rid}:{reaction_text}", metadata={"app_key": self.app_key}))
        return message, timeline_events

    @staticmethod
    def _map_location(row: InstagramMessageRow) -> Optional[MessageLocation]:
        if row.latitude is None or row.longitude is None:
            return None
        return MessageLocation(latitude=float(row.latitude), longitude=float(row.longitude), address=row.location_address)

    @staticmethod
    def _map_attachments(row: InstagramMessageRow, evidence_root: Path) -> List[Attachment]:
        if not row.media_name:
            return []
        filename = Path(row.media_name).name
        return [Attachment(filename=filename, mime_type=row.media_mime_type, size=row.media_size, source_path=InstagramParser._resolve_media(evidence_root, filename), metadata={"type_code": row.type_code})]

    @staticmethod
    def _resolve_media(evidence_root: Path, filename: str) -> Optional[str]:
        for folder in ("instagram_images", "instagram_videos", "instagram_audio", "instagram_documents", "instagram_media"):
            candidate = evidence_root / folder / filename
            if candidate.exists():
                return str(candidate)
        for candidate in evidence_root.rglob(filename):
            return str(candidate)
        return None
