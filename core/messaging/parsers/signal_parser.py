"""Signal messaging parser integrated with the Phase 5.1 Messaging Framework."""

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
from core.messaging.parser_base import (
    MessagingParser,
    ParsedConversation,
    ParsedMessagingData,
    ParsedTimelineEvent,
    ParserContext,
    ParserSource,
)
from core.messaging.parsers.signal_db_reader import (
    SignalDatabaseReader,
    SignalMessageRow,
    SignalThreadRow,
    is_encrypted_signal_db,
    normalize_timestamp,
    recipient_to_external_id,
    thread_to_external_id,
    validate_signal_database,
)
from core.messaging.signal_config import DATABASE_FILENAMES, KNOWN_DATABASE_NAMES, iter_active_packages


class SignalParser(MessagingParser):
    """Parse lawfully acquired Signal ``signal.db`` artifacts."""

    app_key = "signal"
    display_name = "Signal"
    package_names = tuple(pkg.package_name for pkg in iter_active_packages())

    def discover(self, context: ParserContext) -> List[ParserSource]:
        evidence_root = Path(context.evidence_root)
        sources: List[ParserSource] = []
        search_roots = [
            evidence_root / "signal_databases",
            evidence_root / "signal_media",
            evidence_root,
        ]
        seen: Set[str] = set()
        for root in search_roots:
            if not root.exists():
                continue
            for pattern in ("*.db", "*.sqlite", "*.sqlite3"):
                for candidate in root.rglob(pattern):
                    if candidate.name.endswith("-wal") or candidate.name.endswith("-shm"):
                        continue
                    resolved = str(candidate.resolve())
                    if resolved in seen:
                        continue
                    if is_encrypted_signal_db(candidate) or "encrypt" in candidate.name.lower():
                        sources.append(
                            ParserSource(
                                path=resolved,
                                description=f"Encrypted Signal database ({candidate.name})",
                                metadata={"encrypted": True, "package": "org.thoughtcrime.securesms"},
                            )
                        )
                        seen.add(resolved)
                        continue
                    if candidate.name not in DATABASE_FILENAMES and candidate.name not in KNOWN_DATABASE_NAMES:
                        continue
                    sources.append(
                        ParserSource(
                            path=resolved,
                            description=f"Signal database ({candidate.name})",
                            metadata={"package": "org.thoughtcrime.securesms", "filename": candidate.name},
                        )
                    )
                    seen.add(resolved)
        return sources

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return self.validate_source(context, source).is_valid

    def validate_source(self, context: ParserContext, source: ParserSource) -> ParserValidationResult:
        if source.metadata.get("encrypted"):
            return ParserValidationResult.fail(
                "Encrypted Signal database cannot be parsed without decryption"
            )
        return validate_signal_database(source.path)

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedMessagingData:
        validation = self.validate_source(context, source)
        if not validation.is_valid:
            return ParsedMessagingData(warnings=validation.errors)

        parsed = ParsedMessagingData(warnings=list(validation.warnings))
        evidence_root = Path(context.evidence_root)

        with SignalDatabaseReader(source.path) as reader:
            parsed.warnings.extend(reader.warnings)
            for thread in reader.iter_threads():
                try:
                    parsed_conversation, thread_timeline = self._parse_thread(
                        context,
                        source,
                        reader,
                        thread,
                        evidence_root,
                        parsed.warnings,
                    )
                    parsed.conversations.append(parsed_conversation)
                    parsed.timeline_events.extend(thread_timeline)
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse conversation {thread.thread_id}: {exc}")

            for call in reader.iter_call_log():
                try:
                    parsed.timeline_events.append(self._timeline_for_call(call))
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse call log entry {call.call_id}: {exc}")

        return parsed

    def _parse_thread(
        self,
        context: ParserContext,
        source: ParserSource,
        reader: SignalDatabaseReader,
        thread: SignalThreadRow,
        evidence_root: Path,
        warnings: List[str],
    ) -> tuple[ParsedConversation, List[ParsedTimelineEvent]]:
        recipient = reader.recipient_for_id(thread.recipient_id) if thread.recipient_id else None
        conversation_type = CONVERSATION_GROUP if thread.is_group or thread.group_id else CONVERSATION_PRIVATE
        conversation_name = thread.title or self._resolve_thread_name(thread, recipient)

        conversation = Conversation(
            case_number=context.case_number,
            device_uid=context.device_uid,
            app_key=self.app_key,
            external_conversation_id=thread_to_external_id(thread.thread_id),
            conversation_name=conversation_name,
            conversation_type=conversation_type,
            created_time=normalize_timestamp(thread.date),
            evidence_id=source.evidence_id,
            metadata=self._conversation_metadata(thread, recipient, reader.schema_version),
        )

        participants: List[Participant] = []
        members: List[ConversationMember] = []
        seen_profiles: Set[str] = set()
        timeline_events: List[ParsedTimelineEvent] = []

        group_id = thread.group_id or (recipient.group_id if recipient else None)
        if conversation_type == CONVERSATION_GROUP and group_id:
            for row in reader.iter_participants(group_id):
                profile_id = recipient_to_external_id(row.recipient_id)
                if profile_id in seen_profiles:
                    continue
                seen_profiles.add(profile_id)
                participants.append(
                    Participant(
                        display_name=row.display_name or row.username or profile_id,
                        phone=None,
                        username=row.username,
                        profile_identifier=profile_id,
                        metadata={"recipient_id": row.recipient_id, "is_admin": row.is_admin},
                    )
                )
                members.append(
                    ConversationMember(
                        role="admin" if row.is_admin else "member",
                        joined_time=normalize_timestamp(row.joined_date) if row.joined_date else None,
                        left_time=normalize_timestamp(row.left_date) if row.left_date else None,
                        metadata={"recipient_id": row.recipient_id},
                    )
                )
                if row.joined_date:
                    timeline_events.append(
                        ParsedTimelineEvent(
                            event_type="participant_joined",
                            title=f"Participant joined {conversation.conversation_name}",
                            description=row.display_name or row.username,
                            event_timestamp_utc=normalize_timestamp(row.joined_date),
                            dedup_key=f"messaging:signal:participant_joined:{thread.thread_id}:{row.recipient_id}",
                            metadata={"thread_id": thread.thread_id, "app_key": self.app_key},
                        )
                    )
                if row.left_date:
                    timeline_events.append(
                        ParsedTimelineEvent(
                            event_type="participant_left",
                            title=f"Participant left {conversation.conversation_name}",
                            description=row.display_name or row.username,
                            event_timestamp_utc=normalize_timestamp(row.left_date),
                            dedup_key=f"messaging:signal:participant_left:{thread.thread_id}:{row.recipient_id}",
                            metadata={"thread_id": thread.thread_id, "app_key": self.app_key},
                        )
                    )

        if thread.is_group and thread.date:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="group_created",
                    title=f"Group created: {conversation.conversation_name}",
                    event_timestamp_utc=normalize_timestamp(thread.date),
                    dedup_key=f"messaging:signal:group_created:{thread.thread_id}",
                    metadata={"thread_id": thread.thread_id, "app_key": self.app_key},
                )
            )

        messages: List[Message] = []
        for row in reader.iter_messages_for_thread(thread):
            try:
                message, message_timeline = self._map_message_row(
                    reader,
                    row,
                    thread,
                    evidence_root,
                    seen_profiles,
                    participants,
                    recipient,
                )
                messages.append(message)
                timeline_events.extend(message_timeline)
            except Exception as exc:
                warnings.append(f"Skipped corrupted message {row.message_id} in {thread.thread_id}: {exc}")

        return ParsedConversation(conversation=conversation, participants=participants, members=members, messages=messages), timeline_events

    def _map_message_row(
        self,
        reader: SignalDatabaseReader,
        row: SignalMessageRow,
        thread: SignalThreadRow,
        evidence_root: Path,
        seen_profiles: Set[str],
        participants: List[Participant],
        thread_recipient: Optional[object],
    ) -> tuple[Message, List[ParsedTimelineEvent]]:
        timeline_events: List[ParsedTimelineEvent] = []
        sender_recipient = reader.recipient_for_id(row.recipient_id) if row.recipient_id else thread_recipient
        sender_profile = recipient_to_external_id(row.recipient_id) if row.recipient_id else None
        if sender_profile and sender_profile not in seen_profiles:
            seen_profiles.add(sender_profile)
            participants.append(
                Participant(
                    display_name=(sender_recipient.profile_name if sender_recipient else None) or sender_profile,
                    phone=sender_recipient.e164 if sender_recipient else None,
                    username=sender_recipient.username if sender_recipient else None,
                    profile_identifier=sender_profile,
                    metadata={
                        "recipient_id": row.recipient_id,
                        "avatar": sender_recipient.avatar if sender_recipient else None,
                    },
                )
            )

        message_type = reader.map_message_type(row)
        if message_type not in {"text", "image", "video", "audio", "document", "location", "contact", "call", "system"}:
            message_type = MESSAGE_TYPE_UNKNOWN

        body = row.body
        if message_type != MESSAGE_TYPE_TEXT and not body and row.media_name:
            body = row.media_name

        external_id = f"sig-msg-{row.message_id}"
        reply_external_id = reader.reply_external_id(row.reply_to_id)
        attachments = self._map_attachments(row, evidence_root)
        location = self._map_location(row)
        if location:
            message_type = MESSAGE_TYPE_LOCATION

        reactions = [
            MessageReaction(
                reaction=reaction_text,
                participant_external_id=recipient_to_external_id(reactor_id),
                reacted_time=normalize_timestamp(reaction_date),
                metadata={"recipient_id": reactor_id},
            )
            for reactor_id, reaction_text, reaction_date in row.reactions
        ]

        metadata = self._message_metadata(row, message_type)
        message = Message(
            external_message_id=external_id,
            timestamp_utc=normalize_timestamp(row.date_sent or row.date_received),
            message_type=message_type,
            sender_external_id="self" if row.from_me else sender_profile,
            receiver_external_id=sender_profile if row.from_me else "self",
            body=body,
            reply_to_external_id=reply_external_id,
            forwarded=bool(row.forward_owner),
            edited=row.edit_timestamp is not None,
            attachments=attachments,
            reactions=reactions,
            location=location,
            metadata=metadata,
        )

        if row.edit_timestamp:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="message_edited",
                    title="Message edited",
                    description=(body or "")[:120],
                    event_timestamp_utc=normalize_timestamp(row.edit_timestamp),
                    dedup_key=f"messaging:signal:message_edited:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )
        if row.forward_owner:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="message_forwarded",
                    title="Message forwarded",
                    description=(body or "")[:120],
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:signal:message_forwarded:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )
        if attachments:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="attachment_sent",
                    title="Attachment sent" if row.from_me else "Attachment received",
                    description=attachments[0].filename,
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:signal:attachment:{external_id}",
                    metadata={"external_message_id": external_id, "filename": attachments[0].filename, "app_key": self.app_key},
                )
            )
        if location:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="location_shared",
                    title="Location shared",
                    description=location.address or f"{location.latitude}, {location.longitude}",
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:signal:location:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )
        for reactor_id, reaction_text, reaction_date in row.reactions:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="reaction_added",
                    title="Reaction added",
                    description=reaction_text,
                    event_timestamp_utc=normalize_timestamp(reaction_date or row.date_sent),
                    dedup_key=f"messaging:signal:reaction:{external_id}:{reactor_id}:{reaction_text}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )

        return message, timeline_events

    @staticmethod
    def _resolve_thread_name(thread: SignalThreadRow, recipient: Optional[object]) -> str:
        if thread.title:
            return thread.title
        if recipient is not None:
            if getattr(recipient, "profile_name", None):
                return recipient.profile_name
            if getattr(recipient, "username", None):
                return f"@{recipient.username}"
            if getattr(recipient, "e164", None):
                return recipient.e164
        return thread_to_external_id(thread.thread_id)

    @staticmethod
    def _conversation_metadata(
        thread: SignalThreadRow,
        recipient: Optional[object],
        schema_version: Optional[int],
    ) -> Dict[str, object]:
        metadata: Dict[str, object] = {
            "thread_id": thread.thread_id,
            "unread_count": thread.unread_count,
            "schema_version": schema_version,
            "is_group": thread.is_group,
        }
        if recipient is not None:
            metadata.update(
                {
                    "profile_name": getattr(recipient, "profile_name", None),
                    "username": getattr(recipient, "username", None),
                    "e164": getattr(recipient, "e164", None),
                    "avatar": getattr(recipient, "avatar", None),
                }
            )
        return metadata

    @staticmethod
    def _message_metadata(row: SignalMessageRow, message_type: str) -> Dict[str, object]:
        metadata: Dict[str, object] = {
            "from_me": row.from_me,
            "type_code": row.type_code,
            "read_state": row.read_state,
            "timeline_event_type": "message_sent" if row.from_me else "message_received",
            "forward_owner": row.forward_owner,
            "expires_in": row.expires_in,
            "disappearing_message": bool(row.expires_in),
        }
        if message_type == MESSAGE_TYPE_UNKNOWN:
            metadata["unknown_type_code"] = row.type_code
        return metadata

    @staticmethod
    def _map_location(row: SignalMessageRow) -> Optional[MessageLocation]:
        if row.latitude is None or row.longitude is None:
            return None
        return MessageLocation(
            latitude=float(row.latitude),
            longitude=float(row.longitude),
            address=row.location_address,
        )

    @staticmethod
    def _map_attachments(row: SignalMessageRow, evidence_root: Path) -> List[Attachment]:
        if not row.media_name:
            return []
        filename = Path(row.media_name).name
        attachment_type = "voice_note" if row.media_mime_type and "audio" in row.media_mime_type else None
        return [
            Attachment(
                filename=filename,
                mime_type=row.media_mime_type,
                size=row.media_size,
                source_path=SignalParser._resolve_media_source_path(evidence_root, filename),
                metadata={
                    "type_code": row.type_code,
                    "duration_seconds": row.media_duration,
                    "attachment_type": attachment_type,
                },
            )
        ]

    @staticmethod
    def _timeline_for_call(call) -> ParsedTimelineEvent:
        call_kind = "video" if call.video else "voice"
        direction = "Outgoing" if call.outgoing else "Incoming"
        if call.missed:
            event_type = "call_missed"
            title = f"Missed Signal {call_kind} call"
        elif call.duration and call.duration > 0:
            event_type = "call_ended"
            title = f"{direction} Signal {call_kind} call ended"
        else:
            event_type = "call_started"
            title = f"{direction} Signal {call_kind} call started"
        return ParsedTimelineEvent(
            event_type=event_type,
            title=title,
            description=f"Duration: {call.duration or 0}s",
            event_timestamp_utc=normalize_timestamp(call.date),
            dedup_key=f"messaging:signal:call:{call.call_id}:{event_type}",
            metadata={
                "call_id": call.call_id,
                "thread_id": call.thread_id,
                "video": call.video,
                "duration": call.duration,
                "missed": call.missed,
                "app_key": "signal",
            },
        )

    @staticmethod
    def _resolve_media_source_path(evidence_root: Path, filename: str) -> Optional[str]:
        search_dirs = (
            "signal_images",
            "signal_videos",
            "signal_audio",
            "signal_documents",
            "signal_media",
        )
        for folder in search_dirs:
            candidate = evidence_root / folder / filename
            if candidate.exists():
                return str(candidate)
        for candidate in evidence_root.rglob(filename):
            return str(candidate)
        return None
