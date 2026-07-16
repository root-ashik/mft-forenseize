"""Telegram messaging parser integrated with the Phase 5.1 Messaging Framework."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Set

from core.messaging.errors import ParserValidationResult
from core.messaging.models import (
    CONVERSATION_CHANNEL,
    CONVERSATION_GROUP,
    CONVERSATION_PRIVATE,
    MESSAGE_TYPE_CALL,
    MESSAGE_TYPE_LOCATION,
    MESSAGE_TYPE_TEXT,
    MESSAGE_TYPE_UNKNOWN,
    Attachment,
    Conversation,
    ConversationMember,
    Message,
    MessageCall,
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
from core.messaging.parsers.telegram_db_reader import (
    TelegramCallRow,
    TelegramChatRow,
    TelegramDatabaseReader,
    TelegramDialogRow,
    TelegramMessageRow,
    normalize_timestamp,
    uid_to_external_id,
    validate_telegram_database,
)
from core.messaging.telegram_config import DATABASE_FILENAMES, KNOWN_DATABASE_NAMES, iter_active_packages


class TelegramParser(MessagingParser):
    """Parse lawfully acquired Telegram ``cache4.db`` artifacts."""

    app_key = "telegram"
    display_name = "Telegram"
    package_names = tuple(pkg.package_name for pkg in iter_active_packages())

    def discover(self, context: ParserContext) -> List[ParserSource]:
        evidence_root = Path(context.evidence_root)
        sources: List[ParserSource] = []
        search_roots = [
            evidence_root / "telegram_databases",
            evidence_root / "telegram_media",
            evidence_root,
        ]
        seen: Set[str] = set()
        package_by_name = {pkg.package_name: pkg for pkg in iter_active_packages()}
        for root in search_roots:
            if not root.exists():
                continue
            for pattern in ("*.db", "*.sqlite", "*.sqlite3"):
                for candidate in root.rglob(pattern):
                    if candidate.name not in DATABASE_FILENAMES and candidate.name not in KNOWN_DATABASE_NAMES:
                        continue
                    resolved = str(candidate.resolve())
                    if resolved in seen:
                        continue
                    package_name = "org.telegram.messenger"
                    for part in candidate.parts:
                        if part in package_by_name:
                            package_name = part
                            break
                    package_config = package_by_name.get(package_name, next(iter(package_by_name.values())))
                    sources.append(
                        ParserSource(
                            path=resolved,
                            description=f"{package_config.display_name} database ({candidate.name})",
                            metadata={
                                "package": package_config.package_name,
                                "app_key": package_config.app_key,
                                "filename": candidate.name,
                            },
                        )
                    )
                    seen.add(resolved)
        return sources

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return self.validate_source(context, source).is_valid

    def validate_source(self, context: ParserContext, source: ParserSource) -> ParserValidationResult:
        return validate_telegram_database(source.path)

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedMessagingData:
        validation = self.validate_source(context, source)
        if not validation.is_valid:
            return ParsedMessagingData(warnings=validation.errors)

        parsed = ParsedMessagingData(warnings=list(validation.warnings))
        evidence_root = Path(context.evidence_root)

        with TelegramDatabaseReader(source.path) as reader:
            parsed.warnings.extend(reader.warnings)
            conversation_by_uid: Dict[int, ParsedConversation] = {}
            for dialog in reader.iter_dialogs():
                try:
                    parsed_conversation, dialog_timeline = self._parse_dialog(
                        context,
                        source,
                        reader,
                        dialog,
                        evidence_root,
                        parsed.warnings,
                    )
                    parsed.conversations.append(parsed_conversation)
                    conversation_by_uid[dialog.uid] = parsed_conversation
                    parsed.timeline_events.extend(dialog_timeline)
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse conversation {dialog.uid}: {exc}")

            for call in reader.iter_call_log():
                try:
                    if call.uid not in conversation_by_uid:
                        synthetic_dialog = TelegramDialogRow(dialog_uid=call.uid, uid=call.uid)
                        parsed_conversation, dialog_timeline = self._parse_dialog(
                            context,
                            source,
                            reader,
                            synthetic_dialog,
                            evidence_root,
                            parsed.warnings,
                            include_messages=False,
                        )
                        parsed.conversations.append(parsed_conversation)
                        conversation_by_uid[call.uid] = parsed_conversation
                        parsed.timeline_events.extend(dialog_timeline)

                    call_message, call_timeline = self._map_call_to_message(reader, call)
                    if call_message is not None:
                        conversation_by_uid[call.uid].messages.append(call_message)
                    parsed.timeline_events.extend(call_timeline)
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse call log entry {call.call_id}: {exc}")

        return parsed

    def _parse_dialog(
        self,
        context: ParserContext,
        source: ParserSource,
        reader: TelegramDatabaseReader,
        dialog: TelegramDialogRow,
        evidence_root: Path,
        warnings: List[str],
        *,
        include_messages: bool = True,
    ) -> tuple[ParsedConversation, List[ParsedTimelineEvent]]:
        chat = reader.chat_for_uid(dialog.uid)
        user = reader.user_for_uid(dialog.uid) if not chat else None
        app_key = str(source.metadata.get("app_key") or self.app_key)
        conversation_type = self._resolve_conversation_type(dialog.uid, chat, user)
        conversation_name = self._resolve_conversation_name(dialog.uid, chat, user)

        conversation = Conversation(
            case_number=context.case_number,
            device_uid=context.device_uid,
            app_key=app_key,
            external_conversation_id=uid_to_external_id(dialog.uid),
            conversation_name=conversation_name,
            conversation_type=conversation_type,
            created_time=normalize_timestamp(chat.date if chat and chat.date else dialog.date),
            evidence_id=source.evidence_id,
            metadata=self._conversation_metadata(dialog, chat, user, reader.schema_version),
        )

        participants: List[Participant] = []
        members: List[ConversationMember] = []
        seen_profiles: Set[str] = set()
        timeline_events: List[ParsedTimelineEvent] = []

        if conversation_type in (CONVERSATION_GROUP, CONVERSATION_CHANNEL):
            for row in reader.iter_participants(dialog.uid):
                profile_id = uid_to_external_id(row.user_uid)
                if profile_id in seen_profiles:
                    continue
                seen_profiles.add(profile_id)
                participants.append(
                    Participant(
                        display_name=row.display_name or row.username or profile_id,
                        phone=None,
                        username=row.username,
                        profile_identifier=profile_id,
                        metadata={
                            "uid": row.user_uid,
                            "is_admin": row.is_admin,
                            "is_bot": False,
                        },
                    )
                )
                members.append(
                    ConversationMember(
                        role="admin" if row.is_admin else "member",
                        joined_time=normalize_timestamp(row.joined_date) if row.joined_date else None,
                        left_time=normalize_timestamp(row.left_date) if row.left_date else None,
                        metadata={"uid": row.user_uid},
                    )
                )
                if row.joined_date:
                    timeline_events.append(
                        ParsedTimelineEvent(
                            event_type="participant_joined",
                            title=f"Participant joined {conversation.conversation_name}",
                            description=row.display_name or row.username,
                            event_timestamp_utc=normalize_timestamp(row.joined_date),
                            dedup_key=f"messaging:telegram:participant_joined:{dialog.uid}:{row.user_uid}",
                            metadata={"conversation_uid": dialog.uid, "app_key": self.app_key},
                        )
                    )
                if row.left_date:
                    timeline_events.append(
                        ParsedTimelineEvent(
                            event_type="participant_left",
                            title=f"Participant left {conversation.conversation_name}",
                            description=row.display_name or row.username,
                            event_timestamp_utc=normalize_timestamp(row.left_date),
                            dedup_key=f"messaging:telegram:participant_left:{dialog.uid}:{row.user_uid}",
                            metadata={"conversation_uid": dialog.uid, "app_key": self.app_key},
                        )
                    )

        if chat and chat.date:
            event_type = "channel_created" if conversation_type == CONVERSATION_CHANNEL else "group_created"
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type=event_type,
                    title=f"{'Channel' if conversation_type == CONVERSATION_CHANNEL else 'Group'} created: {conversation.conversation_name}",
                    event_timestamp_utc=normalize_timestamp(chat.date),
                    dedup_key=f"messaging:telegram:{event_type}:{dialog.uid}",
                    metadata={"conversation_uid": dialog.uid, "app_key": self.app_key},
                )
            )

        messages: List[Message] = []
        if include_messages:
            for row in reader.iter_messages_for_dialog(dialog):
                try:
                    message, message_timeline = self._map_message_row(
                        reader,
                        row,
                        dialog,
                        evidence_root,
                        seen_profiles,
                        participants,
                    )
                    messages.append(message)
                    timeline_events.extend(message_timeline)
                except Exception as exc:
                    warnings.append(f"Skipped corrupted message {row.message_id} in {dialog.uid}: {exc}")

        parsed_conversation = ParsedConversation(
            conversation=conversation,
            participants=participants,
            members=members,
            messages=messages,
        )
        return parsed_conversation, timeline_events

    def _map_message_row(
        self,
        reader: TelegramDatabaseReader,
        row: TelegramMessageRow,
        dialog: TelegramDialogRow,
        evidence_root: Path,
        seen_profiles: Set[str],
        participants: List[Participant],
    ) -> tuple[Message, List[ParsedTimelineEvent]]:
        timeline_events: List[ParsedTimelineEvent] = []
        sender_profile = uid_to_external_id(row.from_uid) if row.from_uid is not None else None
        if sender_profile and sender_profile not in seen_profiles:
            seen_profiles.add(sender_profile)
            user = reader.user_for_uid(row.from_uid)
            display_name = None
            if user:
                display_name = " ".join(part for part in (user.first_name, user.last_name) if part).strip() or user.username
            participants.append(
                Participant(
                    display_name=display_name or sender_profile,
                    username=user.username if user else None,
                    profile_identifier=sender_profile,
                    metadata={"uid": row.from_uid, "is_bot": user.is_bot if user else False},
                )
            )

        message_type = reader.map_message_type(row)
        if message_type not in {
            "text",
            "image",
            "video",
            "audio",
            "document",
            "location",
            "contact",
            "call",
            "system",
        }:
            message_type = MESSAGE_TYPE_UNKNOWN

        body = row.body
        if row.poll_question:
            body = row.poll_question
        if message_type != MESSAGE_TYPE_TEXT and not body and row.media_name:
            body = row.media_name

        external_id = f"tg-msg-{row.message_id}"
        reply_external_id = reader.reply_external_id(row.reply_to_mid)
        attachments = self._map_attachments(row, evidence_root)
        location = self._map_location(row)
        if location:
            message_type = MESSAGE_TYPE_LOCATION

        reactions = [
            MessageReaction(
                reaction=reaction_text,
                participant_external_id=uid_to_external_id(reactor_uid),
                reacted_time=normalize_timestamp(reaction_date),
                metadata={"uid": reactor_uid},
            )
            for reactor_uid, reaction_text, reaction_date in row.reactions
        ]

        metadata = self._message_metadata(row, message_type)
        message = Message(
            external_message_id=external_id,
            timestamp_utc=normalize_timestamp(row.date),
            message_type=message_type,
            sender_external_id="self" if row.from_me else sender_profile,
            receiver_external_id=sender_profile if row.from_me else "self",
            body=body,
            reply_to_external_id=reply_external_id,
            forwarded=row.fwd_from_uid is not None,
            edited=row.edit_date is not None,
            attachments=attachments,
            reactions=reactions,
            location=location,
            metadata=metadata,
        )

        if row.edit_date:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="message_edited",
                    title="Message edited",
                    description=(body or "")[:120],
                    event_timestamp_utc=normalize_timestamp(row.edit_date),
                    dedup_key=f"messaging:telegram:message_edited:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )
        if row.pinned:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="message_pinned",
                    title="Message pinned",
                    description=(body or "")[:120],
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:telegram:message_pinned:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )
        if row.fwd_from_uid is not None:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="message_forwarded",
                    title="Message forwarded",
                    description=(body or "")[:120],
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:telegram:message_forwarded:{external_id}",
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
                    dedup_key=f"messaging:telegram:attachment:{external_id}",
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
                    dedup_key=f"messaging:telegram:location:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )
        if row.poll_question:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="poll_created",
                    title="Poll created",
                    description=row.poll_question,
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:telegram:poll:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )
        for reactor_uid, reaction_text, reaction_date in row.reactions:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="reaction_added",
                    title="Reaction added",
                    description=reaction_text,
                    event_timestamp_utc=normalize_timestamp(reaction_date or row.date),
                    dedup_key=f"messaging:telegram:reaction:{external_id}:{reactor_uid}:{reaction_text}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )

        return message, timeline_events

    @staticmethod
    def _resolve_conversation_type(
        uid: int,
        chat: Optional[TelegramChatRow],
        user: Optional[object],
    ) -> str:
        if chat:
            if chat.is_broadcast:
                return CONVERSATION_CHANNEL
            if chat.is_megagroup or (chat.participants_count or 0) > 2:
                return CONVERSATION_GROUP
            return CONVERSATION_GROUP
        if user is not None:
            return CONVERSATION_PRIVATE
        if uid < 0:
            return CONVERSATION_GROUP
        return CONVERSATION_PRIVATE

    @staticmethod
    def _resolve_conversation_name(
        uid: int,
        chat: Optional[TelegramChatRow],
        user: Optional[object],
    ) -> str:
        if chat and chat.title:
            return chat.title
        if user is not None:
            display = " ".join(
                part for part in (getattr(user, "first_name", None), getattr(user, "last_name", None)) if part
            ).strip()
            if display:
                return display
            if getattr(user, "username", None):
                return f"@{user.username}"
        return uid_to_external_id(uid)

    @staticmethod
    def _conversation_metadata(
        dialog: TelegramDialogRow,
        chat: Optional[TelegramChatRow],
        user: Optional[object],
        schema_version: Optional[int],
    ) -> Dict[str, object]:
        metadata: Dict[str, object] = {
            "uid": dialog.uid,
            "pinned": dialog.pinned,
            "archived": dialog.archived,
            "unread_count": dialog.unread_count,
            "schema_version": schema_version,
        }
        if chat:
            metadata.update(
                {
                    "about": chat.about,
                    "participants_count": chat.participants_count,
                    "creator_uid": chat.creator_uid,
                    "is_broadcast": chat.is_broadcast,
                    "is_megagroup": chat.is_megagroup,
                }
            )
        if user is not None:
            metadata.update(
                {
                    "username": getattr(user, "username", None),
                    "phone": getattr(user, "phone", None),
                    "is_bot": getattr(user, "is_bot", False),
                }
            )
        return metadata

    @staticmethod
    def _message_metadata(row: TelegramMessageRow, message_type: str) -> Dict[str, object]:
        metadata: Dict[str, object] = {
            "from_me": row.from_me,
            "media_code": row.media_code,
            "read_state": row.read_state,
            "pinned": row.pinned,
            "timeline_event_type": "message_sent" if row.from_me else "message_received",
            "fwd_from_uid": row.fwd_from_uid,
            "poll_options": row.poll_options,
            "poll_votes": row.poll_votes,
        }
        if message_type == MESSAGE_TYPE_UNKNOWN:
            metadata["unknown_media_code"] = row.media_code
        return metadata

    @staticmethod
    def _map_location(row: TelegramMessageRow) -> Optional[MessageLocation]:
        if row.latitude is None or row.longitude is None:
            return None
        return MessageLocation(
            latitude=float(row.latitude),
            longitude=float(row.longitude),
            address=row.location_address or row.location_title,
            metadata={"title": row.location_title},
        )

    @staticmethod
    def _map_attachments(row: TelegramMessageRow, evidence_root: Path) -> List[Attachment]:
        if not row.media_name:
            return []
        filename = Path(row.media_name).name
        return [
            Attachment(
                filename=filename,
                mime_type=row.media_mime_type,
                size=row.media_size,
                source_path=TelegramParser._resolve_media_source_path(evidence_root, filename),
                metadata={
                    "media_code": row.media_code,
                    "duration_seconds": row.media_duration,
                },
            )
        ]

    def _map_call_to_message(
        self,
        reader: TelegramDatabaseReader,
        call: TelegramCallRow,
    ) -> tuple[Optional[Message], List[ParsedTimelineEvent]]:
        timeline_events = [self._timeline_for_call(call)]

        call_kind = "video" if call.video else "voice"
        direction = "outgoing" if call.outgoing else "incoming"
        if call.missed:
            body = f"Missed {call_kind} call"
        elif call.duration and call.duration > 0:
            body = f"{direction.capitalize()} {call_kind} call ({call.duration}s)"
        else:
            body = f"{direction.capitalize()} {call_kind} call"

        call_record = MessageCall(
            call_type=call_kind,
            call_direction=direction,
            duration_seconds=call.duration,
            started_time=normalize_timestamp(call.date),
            participant_external_id=uid_to_external_id(call.uid),
            metadata={
                "missed": call.missed,
                "call_id": call.call_id,
            },
        )
        message = Message(
            external_message_id=f"tg-call-{call.call_id}",
            timestamp_utc=normalize_timestamp(call.date),
            message_type=MESSAGE_TYPE_CALL,
            sender_external_id="self" if call.outgoing else uid_to_external_id(call.uid),
            receiver_external_id=uid_to_external_id(call.uid) if call.outgoing else "self",
            body=body,
            call=call_record,
            metadata={
                "call_id": call.call_id,
                "video": call.video,
                "missed": call.missed,
                "duration": call.duration,
            },
        )
        return message, timeline_events

    @staticmethod
    def _timeline_for_call(call) -> ParsedTimelineEvent:
        call_kind = "video" if call.video else "voice"
        direction = "Outgoing" if call.outgoing else "Incoming"
        if call.missed:
            event_type = "call_missed"
            title = f"Missed Telegram {call_kind} call"
        elif call.duration and call.duration > 0:
            event_type = "call_ended"
            title = f"{direction} Telegram {call_kind} call ended"
        else:
            event_type = "call_started"
            title = f"{direction} Telegram {call_kind} call started"
        return ParsedTimelineEvent(
            event_type=event_type,
            title=title,
            description=f"Duration: {call.duration or 0}s",
            event_timestamp_utc=normalize_timestamp(call.date),
            dedup_key=f"messaging:telegram:call:{call.call_id}:{event_type}",
            metadata={
                "call_id": call.call_id,
                "uid": call.uid,
                "video": call.video,
                "duration": call.duration,
                "missed": call.missed,
                "app_key": "telegram",
            },
        )

    @staticmethod
    def _resolve_media_source_path(evidence_root: Path, filename: str) -> Optional[str]:
        search_dirs = (
            "telegram_images",
            "telegram_videos",
            "telegram_audio",
            "telegram_documents",
            "telegram_media",
            "Telegram Images",
            "Telegram Video",
            "Telegram Documents",
            "Telegram Audio",
            "Telegram Voice Messages",
            "Telegram Animated Gifs",
            "Telegram Stickers",
            "Telegram Profile Photos",
        )
        for folder in search_dirs:
            direct = evidence_root / folder / filename
            if direct.exists():
                return str(direct)
            for candidate in evidence_root.rglob(folder):
                if candidate.is_dir():
                    nested = candidate / filename
                    if nested.exists():
                        return str(nested)
        for candidate in evidence_root.rglob(filename):
            if candidate.is_file():
                return str(candidate)
        return None
