"""Facebook Messenger parser integrated with the Messaging Framework."""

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
from core.messaging.messenger_config import DATABASE_FILENAMES, KNOWN_DATABASE_NAMES, iter_active_packages
from core.messaging.parser_base import (
    MessagingParser,
    ParsedConversation,
    ParsedMessagingData,
    ParsedTimelineEvent,
    ParserContext,
    ParserSource,
)
from core.messaging.parsers.messenger_db_reader import (
    MessengerDatabaseReader,
    MessengerMessageRow,
    MessengerThreadRow,
    is_encrypted_messenger_db,
    normalize_timestamp,
    participant_to_external_id,
    thread_to_external_id,
    validate_messenger_database,
)


class MessengerParser(MessagingParser):
    app_key = "messenger"
    display_name = "Facebook Messenger"
    package_names = tuple(pkg.package_name for pkg in iter_active_packages())

    def discover(self, context: ParserContext) -> List[ParserSource]:
        evidence_root = Path(context.evidence_root)
        sources: List[ParserSource] = []
        seen: Set[str] = set()
        search_roots = (
            evidence_root / "messenger_databases",
            evidence_root / "messenger_media",
            evidence_root,
        )
        known_names = set(DATABASE_FILENAMES) | set(KNOWN_DATABASE_NAMES)

        def _append(candidate: Path) -> None:
            if candidate.name.endswith(("-wal", "-shm")):
                return
            resolved = str(candidate.resolve())
            if resolved in seen:
                return
            if is_encrypted_messenger_db(candidate):
                sources.append(
                    ParserSource(
                        path=resolved,
                        description=f"Encrypted Messenger database ({candidate.name})",
                        metadata={"encrypted": True},
                    )
                )
                seen.add(resolved)
                return
            if candidate.name not in known_names:
                return
            sources.append(
                ParserSource(
                    path=resolved,
                    description=f"Messenger database ({candidate.name})",
                    metadata={"package": "com.facebook.orca", "filename": candidate.name},
                )
            )
            seen.add(resolved)

        for root in search_roots:
            if not root.exists():
                continue
            for pattern in ("*.db", "*.sqlite", "*.sqlite3"):
                for candidate in root.rglob(pattern):
                    _append(candidate)
            for filename in known_names:
                if "." in filename:
                    continue
                for candidate in root.rglob(filename):
                    if candidate.is_file():
                        _append(candidate)
        return sources

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return self.validate_source(context, source).is_valid

    def validate_source(self, context: ParserContext, source: ParserSource) -> ParserValidationResult:
        if source.metadata.get("encrypted"):
            return ParserValidationResult.fail("Encrypted Messenger database cannot be parsed without decryption")
        return validate_messenger_database(source.path)

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedMessagingData:
        validation = self.validate_source(context, source)
        if not validation.is_valid:
            return ParsedMessagingData(warnings=validation.errors)
        parsed = ParsedMessagingData(warnings=list(validation.warnings))
        evidence_root = Path(context.evidence_root)
        with MessengerDatabaseReader(source.path) as reader:
            parsed.warnings.extend(reader.warnings)
            for thread in reader.iter_threads():
                try:
                    conv, events = self._parse_thread(context, source, reader, thread, evidence_root, parsed.warnings)
                    parsed.conversations.append(conv)
                    parsed.timeline_events.extend(events)
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse conversation {thread.thread_id}: {exc}")
            for call in reader.iter_call_log():
                try:
                    parsed.timeline_events.append(self._timeline_for_call(call))
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse call {call.call_id}: {exc}")
        return parsed

    def _parse_thread(self, context, source, reader, thread: MessengerThreadRow, evidence_root, warnings):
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
        if conversation_type == CONVERSATION_GROUP:
            for row in reader.iter_participants(thread.thread_id):
                profile_id = participant_to_external_id(row.participant_id)
                if profile_id in seen:
                    continue
                seen.add(profile_id)
                participants.append(Participant(display_name=row.display_name or row.username or profile_id, username=row.username, profile_identifier=profile_id, metadata={"avatar": row.avatar, "is_admin": row.is_admin}))
                members.append(ConversationMember(role="admin" if row.is_admin else "member", joined_time=normalize_timestamp(row.joined_date) if row.joined_date else None, left_time=normalize_timestamp(row.left_date) if row.left_date else None))
                if row.joined_date:
                    timeline_events.append(ParsedTimelineEvent(event_type="participant_joined", title=f"Participant joined {conversation.conversation_name}", event_timestamp_utc=normalize_timestamp(row.joined_date), dedup_key=f"messaging:messenger:participant_joined:{thread.thread_id}:{row.participant_id}", metadata={"app_key": self.app_key}))
                if row.left_date:
                    timeline_events.append(ParsedTimelineEvent(event_type="participant_left", title=f"Participant left {conversation.conversation_name}", event_timestamp_utc=normalize_timestamp(row.left_date), dedup_key=f"messaging:messenger:participant_left:{thread.thread_id}:{row.participant_id}", metadata={"app_key": self.app_key}))
        if thread.is_group and thread.date:
            timeline_events.append(ParsedTimelineEvent(event_type="group_created", title=f"Group created: {conversation.conversation_name}", event_timestamp_utc=normalize_timestamp(thread.date), dedup_key=f"messaging:messenger:group_created:{thread.thread_id}", metadata={"app_key": self.app_key}))
        messages: List[Message] = []
        for row in reader.iter_messages_for_thread(thread):
            try:
                message, msg_events = self._map_message_row(reader, row, evidence_root, seen, participants)
                messages.append(message)
                timeline_events.extend(msg_events)
            except Exception as exc:
                warnings.append(f"Skipped corrupted message {row.message_id}: {exc}")
        return ParsedConversation(conversation=conversation, participants=participants, members=members, messages=messages), timeline_events

    def _map_message_row(self, reader, row: MessengerMessageRow, evidence_root, seen, participants):
        timeline_events: List[ParsedTimelineEvent] = []
        sender_profile = participant_to_external_id(row.sender_id) if row.sender_id else None
        if sender_profile and sender_profile not in seen:
            seen.add(sender_profile)
            participants.append(Participant(display_name=sender_profile, profile_identifier=sender_profile))
        message_type = reader.map_message_type(row)
        if message_type not in {"text", "image", "video", "audio", "document", "location", "contact", "call"}:
            message_type = MESSAGE_TYPE_UNKNOWN
        body = row.body or row.contact_name or row.media_name
        external_id = f"fb-msg-{row.message_id}"
        attachments = self._map_attachments(row, evidence_root)
        location = self._map_location(row)
        if location:
            message_type = MESSAGE_TYPE_LOCATION
        reactions = [MessageReaction(reaction=r, participant_external_id=participant_to_external_id(pid), reacted_time=normalize_timestamp(d), metadata={"participant_id": pid}) for pid, r, d in row.reactions]
        message = Message(
            external_message_id=external_id,
            timestamp_utc=normalize_timestamp(row.timestamp),
            message_type=message_type,
            sender_external_id="self" if row.from_me else sender_profile,
            receiver_external_id=sender_profile if row.from_me else "self",
            body=body if body != row.media_name or message_type == MESSAGE_TYPE_TEXT else body,
            reply_to_external_id=reader.reply_external_id(row.reply_to_id),
            forwarded=bool(row.forward_owner),
            edited=row.edit_timestamp is not None,
            attachments=attachments,
            reactions=reactions,
            location=location,
            metadata={"from_me": row.from_me, "read_state": row.read_state, "type_code": row.type_code, "timeline_event_type": "message_sent" if row.from_me else "message_received"},
        )
        if row.edit_timestamp:
            timeline_events.append(ParsedTimelineEvent(event_type="message_edited", title="Message edited", description=(body or "")[:120], event_timestamp_utc=normalize_timestamp(row.edit_timestamp), dedup_key=f"messaging:messenger:message_edited:{external_id}", metadata={"app_key": self.app_key}))
        if attachments:
            timeline_events.append(ParsedTimelineEvent(event_type="attachment_sent", title="Attachment sent" if row.from_me else "Attachment received", description=attachments[0].filename, event_timestamp_utc=message.timestamp_utc, dedup_key=f"messaging:messenger:attachment:{external_id}", metadata={"app_key": self.app_key}))
        if location:
            timeline_events.append(ParsedTimelineEvent(event_type="location_shared", title="Location shared", description=location.address, event_timestamp_utc=message.timestamp_utc, dedup_key=f"messaging:messenger:location:{external_id}", metadata={"app_key": self.app_key}))
        for pid, reaction_text, reaction_date in row.reactions:
            timeline_events.append(ParsedTimelineEvent(event_type="reaction_added", title="Reaction added", description=reaction_text, event_timestamp_utc=normalize_timestamp(reaction_date or row.timestamp), dedup_key=f"messaging:messenger:reaction:{external_id}:{pid}:{reaction_text}", metadata={"app_key": self.app_key}))
        return message, timeline_events

    @staticmethod
    def _map_location(row: MessengerMessageRow) -> Optional[MessageLocation]:
        if row.latitude is None or row.longitude is None:
            return None
        return MessageLocation(latitude=float(row.latitude), longitude=float(row.longitude), address=row.location_address)

    @staticmethod
    def _map_attachments(row: MessengerMessageRow, evidence_root: Path) -> List[Attachment]:
        if not row.media_name:
            return []
        filename = Path(row.media_name).name
        return [Attachment(filename=filename, mime_type=row.media_mime_type, size=row.media_size, source_path=MessengerParser._resolve_media(evidence_root, filename), metadata={"type_code": row.type_code, "duration_seconds": row.media_duration})]

    @staticmethod
    def _timeline_for_call(call) -> ParsedTimelineEvent:
        kind = "video" if call.video else "voice"
        direction = "Outgoing" if call.outgoing else "Incoming"
        if call.missed:
            event_type, title = "call_missed", f"Missed Messenger {kind} call"
        elif call.duration and call.duration > 0:
            event_type, title = "call_ended", f"{direction} Messenger {kind} call ended"
        else:
            event_type, title = "call_started", f"{direction} Messenger {kind} call started"
        return ParsedTimelineEvent(event_type=event_type, title=title, description=f"Duration: {call.duration or 0}s", event_timestamp_utc=normalize_timestamp(call.date), dedup_key=f"messaging:messenger:call:{call.call_id}:{event_type}", metadata={"app_key": "messenger"})

    @staticmethod
    def _resolve_media(evidence_root: Path, filename: str) -> Optional[str]:
        for folder in ("messenger_images", "messenger_videos", "messenger_audio", "messenger_documents", "messenger_media"):
            candidate = evidence_root / folder / filename
            if candidate.exists():
                return str(candidate)
        for candidate in evidence_root.rglob(filename):
            return str(candidate)
        return None
