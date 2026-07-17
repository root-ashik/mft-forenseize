"""WhatsApp messaging parser integrated with the Phase 5.1 Messaging Framework."""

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
from core.messaging.parsers.whatsapp_db_reader import (
    WhatsAppChatRow,
    WhatsAppDatabaseReader,
    WhatsAppMessageRow,
    jid_to_profile_id,
    normalize_timestamp,
    validate_whatsapp_database,
)
from core.messaging.media_file_resolver import MediaFileResolver
from core.messaging.parsers.whatsapp_wal_merge import prepare_wal_merged_database
from core.messaging.whatsapp_config import DATABASE_FILENAMES, iter_active_packages
from core.messaging.whatsapp_backup_decrypt import (
    decrypt_whatsapp_backup,
    decrypted_output_path,
    is_crypt_backup_path,
)
from core.messaging.whatsapp_key_resolver import resolve_backup_key


def _safe_call_duration(value: object) -> Optional[int]:
    if value in (None, "", "NULL", "null"):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class WhatsAppParser(MessagingParser):
    """Parse lawfully acquired WhatsApp ``msgstore.db`` artifacts."""

    app_key = "whatsapp"
    display_name = "WhatsApp"
    package_names = tuple(pkg.package_name for pkg in iter_active_packages())

    def discover(self, context: ParserContext) -> List[ParserSource]:
        evidence_root = Path(context.evidence_root)
        sources: List[ParserSource] = []
        seen: Set[str] = set()

        def _add_db(candidate: Path, *, encrypted: bool = False) -> None:
            resolved = str(candidate.resolve())
            if resolved in seen or not candidate.is_file():
                return
            if not encrypted and candidate.name != "msgstore.db":
                return
            seen.add(resolved)
            if encrypted:
                sources.append(
                    ParserSource(
                        path=resolved,
                        description=f"Encrypted WhatsApp database ({candidate.name})",
                        metadata={"encrypted": True, "package": "com.whatsapp"},
                    )
                )
                return
            sources.append(
                ParserSource(
                    path=resolved,
                    description=f"WhatsApp database ({candidate.name})",
                    metadata={"package": "com.whatsapp", "filename": candidate.name},
                )
            )

        preferred = (
            evidence_root
            / "whatsapp_databases"
            / "decrypted"
            / "whatsapp_databases"
            / "com.whatsapp"
            / "backup_directory"
            / "msgstore.db",
            evidence_root
            / "whatsapp_databases"
            / "decrypted"
            / "whatsapp_documents"
            / "com.whatsapp"
            / "backup_directory"
            / "msgstore.db",
            evidence_root / "whatsapp_databases" / "msgstore.db",
            evidence_root / "whatsapp_chats" / "msgstore.db",
        )
        for candidate in preferred:
            _add_db(candidate)

        search_roots = (
            evidence_root / "whatsapp_databases" / "decrypted",
            evidence_root / "whatsapp_databases",
            evidence_root / "whatsapp_chats",
        )
        for root in search_roots:
            if not root.exists():
                continue
            for candidate in root.rglob("msgstore.db"):
                _add_db(candidate)
            for pattern in ("msgstore.db.crypt14", "msgstore.db.crypt15", "msgstore.db.crypt12"):
                for candidate in root.rglob(pattern):
                    if candidate.name in DATABASE_FILENAMES:
                        _add_db(candidate, encrypted=True)
        return sources

    def validate(self, context: ParserContext, source: ParserSource) -> bool:
        return self.validate_source(context, source).is_valid

    def _try_decrypt_source(self, context: ParserContext, source: ParserSource) -> Optional[Path]:
        encrypted_path = Path(source.path)
        if not is_crypt_backup_path(encrypted_path):
            return None

        evidence_root = Path(context.evidence_root)
        output_path = decrypted_output_path(encrypted_path, evidence_root)
        if output_path.exists() and output_path.stat().st_size > 0:
            return output_path

        key = resolve_backup_key(evidence_root)
        if key is None:
            return None

        result = decrypt_whatsapp_backup(encrypted_path, key, output_path)
        return output_path if result.success else None

    def validate_source(self, context: ParserContext, source: ParserSource) -> ParserValidationResult:
        if source.metadata.get("encrypted"):
            decrypted = self._try_decrypt_source(context, source)
            if decrypted is None:
                return ParserValidationResult.fail(
                    "Encrypted WhatsApp backup — provide the 64-character E2E backup key to decrypt"
                )
            return validate_whatsapp_database(str(decrypted))
        return validate_whatsapp_database(source.path)

    def parse(self, context: ParserContext, source: ParserSource) -> ParsedMessagingData:
        parse_path = source.path
        if source.metadata.get("encrypted"):
            decrypted = self._try_decrypt_source(context, source)
            if decrypted is None:
                return ParsedMessagingData(
                    warnings=["Encrypted WhatsApp backup could not be decrypted — backup key required"]
                )
            parse_path = str(decrypted)

        validation = validate_whatsapp_database(parse_path)
        if not validation.is_valid:
            return ParsedMessagingData(warnings=validation.errors)

        parsed = ParsedMessagingData(warnings=list(validation.warnings))
        evidence_root = Path(context.evidence_root)
        seen_message_ids: Set[int] = set()
        media_resolver = MediaFileResolver(evidence_root)
        media_resolver.load()
        progress = context.progress_callback

        with WhatsAppDatabaseReader(parse_path) as reader:
            parsed.warnings.extend(reader.warnings)
            try:
                chats = reader.iter_chats()
            except Exception as exc:
                parsed.warnings.append(f"Chat list query failed, using message fallback: {exc}")
                chats = reader._chats_from_messages()

            total_chats = len(chats)
            conversation_by_jid: Dict[str, ParsedConversation] = {}
            for chat_index, chat in enumerate(chats):
                if progress is not None and (
                    chat_index == 0 or chat_index == total_chats - 1 or chat_index % 10 == 0
                ):
                    label = chat.subject or chat.jid
                    progress(
                        72 + int(12 * chat_index / max(1, total_chats)),
                        "Parsing WhatsApp chats",
                        f"Chat {chat_index + 1:,} of {total_chats:,}: {label}",
                    )
                try:
                    parsed_conversation, chat_timeline = self._parse_chat(
                        context,
                        source,
                        reader,
                        chat,
                        evidence_root,
                        parsed.warnings,
                        media_resolver=media_resolver,
                    )
                    parsed.conversations.append(parsed_conversation)
                    conversation_by_jid[chat.jid] = parsed_conversation
                    parsed.timeline_events.extend(chat_timeline)
                    for message in parsed_conversation.messages:
                        if message.external_message_id and message.external_message_id.startswith("wa-msg-"):
                            try:
                                seen_message_ids.add(int(message.external_message_id.split("-", 2)[-1]))
                            except ValueError:
                                continue
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse conversation {chat.jid}: {exc}")

            for call in reader.iter_call_log():
                try:
                    if call.jid not in conversation_by_jid:
                        synthetic = WhatsAppChatRow(
                            chat_id=int(call.call_id),
                            jid=call.jid,
                            subject=None,
                            created_timestamp=None,
                            is_group=False,
                        )
                        parsed_conversation, chat_timeline = self._parse_chat(
                            context,
                            source,
                            reader,
                            synthetic,
                            evidence_root,
                            parsed.warnings,
                            media_resolver=media_resolver,
                        )
                        parsed.conversations.append(parsed_conversation)
                        conversation_by_jid[call.jid] = parsed_conversation
                        parsed.timeline_events.extend(chat_timeline)

                    call_message, call_timeline = self._map_call_log_to_message(call)
                    if call_message is not None:
                        conversation_by_jid[call.jid].messages.append(call_message)
                    parsed.timeline_events.extend(call_timeline)
                except Exception as exc:
                    parsed.warnings.append(f"Failed to parse call log entry {call.call_id}: {exc}")

        wal_messages = self._parse_wal_recovered_messages(
            parse_path,
            context,
            source,
            evidence_root,
            seen_message_ids,
            parsed.warnings,
            media_resolver=media_resolver,
        )
        if wal_messages:
            self._merge_recovered_messages(parsed, wal_messages, parsed.warnings)

        return parsed

    def _parse_chat(
        self,
        context: ParserContext,
        source: ParserSource,
        reader: WhatsAppDatabaseReader,
        chat: WhatsAppChatRow,
        evidence_root: Path,
        warnings: List[str],
        *,
        media_resolver: Optional[MediaFileResolver] = None,
    ) -> tuple[ParsedConversation, List[ParsedTimelineEvent]]:
        conversation_type = self._resolve_conversation_type(chat)
        conversation = Conversation(
            case_number=context.case_number,
            device_uid=context.device_uid,
            app_key=self.app_key,
            external_conversation_id=chat.jid,
            conversation_name=self._conversation_display_name(chat, reader),
            conversation_type=conversation_type,
            created_time=normalize_timestamp(chat.created_timestamp) if chat.created_timestamp else None,
            evidence_id=source.evidence_id,
            metadata=self._conversation_metadata(chat, reader.schema_version),
        )

        participants: List[Participant] = []
        members: List[ConversationMember] = []
        seen_profiles: Set[str] = set()
        timeline_events: List[ParsedTimelineEvent] = []

        if chat.is_group or conversation_type == CONVERSATION_GROUP:
            for row in reader.iter_group_participants(chat.jid):
                profile_id = jid_to_profile_id(row.participant_jid) or row.participant_jid
                if profile_id in seen_profiles:
                    continue
                seen_profiles.add(profile_id)
                participants.append(
                    Participant(
                        display_name=row.display_name or row.push_name or profile_id,
                        phone=profile_id if profile_id.isdigit() else None,
                        username=row.push_name,
                        profile_identifier=profile_id,
                        metadata={
                            "jid": row.participant_jid,
                            "push_name": row.push_name,
                            "is_admin": row.is_admin,
                        },
                    )
                )
                members.append(
                    ConversationMember(
                        role="admin" if row.is_admin else "member",
                        joined_time=normalize_timestamp(row.join_time) if row.join_time else None,
                        left_time=normalize_timestamp(row.leave_time) if row.leave_time else None,
                        metadata={"jid": row.participant_jid},
                    )
                )
                if row.join_time:
                    timeline_events.append(
                        ParsedTimelineEvent(
                            event_type="participant_added",
                            title=f"Participant added to {conversation.conversation_name}",
                            description=row.participant_jid,
                            event_timestamp_utc=normalize_timestamp(row.join_time),
                            dedup_key=f"messaging:whatsapp:participant_added:{chat.jid}:{row.participant_jid}",
                            metadata={"conversation_jid": chat.jid, "app_key": self.app_key},
                        )
                    )
                if row.leave_time:
                    timeline_events.append(
                        ParsedTimelineEvent(
                            event_type="participant_removed",
                            title=f"Participant removed from {conversation.conversation_name}",
                            description=row.participant_jid,
                            event_timestamp_utc=normalize_timestamp(row.leave_time),
                            dedup_key=f"messaging:whatsapp:participant_removed:{chat.jid}:{row.participant_jid}",
                            metadata={"conversation_jid": chat.jid, "app_key": self.app_key},
                        )
                    )

        messages: List[Message] = []

        if chat.created_timestamp and chat.is_group:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="group_created",
                    title=f"Group created: {conversation.conversation_name}",
                    event_timestamp_utc=normalize_timestamp(chat.created_timestamp),
                    dedup_key=f"messaging:whatsapp:group_created:{chat.jid}",
                    metadata={"conversation_jid": chat.jid, "app_key": self.app_key},
                )
            )

        for row in reader.iter_messages_for_chat(chat):
            try:
                message, message_timeline = self._map_message_row(
                    reader,
                    row,
                    chat,
                    evidence_root,
                    seen_profiles,
                    participants,
                    media_resolver=media_resolver,
                )
                messages.append(message)
                timeline_events.extend(message_timeline)
            except Exception as exc:
                warnings.append(f"Skipped corrupted message {row.message_id} in {chat.jid}: {exc}")

        parsed_conversation = ParsedConversation(
            conversation=conversation,
            participants=participants,
            members=members,
            messages=messages,
        )
        return parsed_conversation, timeline_events

    def _map_message_row(
        self,
        reader: WhatsAppDatabaseReader,
        row: WhatsAppMessageRow,
        chat: WhatsAppChatRow,
        evidence_root: Path,
        seen_profiles: Set[str],
        participants: List[Participant],
        *,
        recovered: bool = False,
        media_resolver: Optional[MediaFileResolver] = None,
    ) -> tuple[Message, List[ParsedTimelineEvent]]:
        timeline_events: List[ParsedTimelineEvent] = []
        sender_profile = self._resolve_sender_profile(reader, row, chat)
        if sender_profile and sender_profile not in seen_profiles:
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

        message_type = reader.map_message_type(
            row.media_wa_type,
            mime_type=row.media_mime_type,
            view_once=row.view_once,
        )
        if row.poll_question:
            message_type = MESSAGE_TYPE_TEXT
        if row.vcard_data or row.contact_name:
            message_type = "contact"
        if message_type == "unknown":
            message_type = "unknown"

        body = row.media_caption or row.body
        if message_type != MESSAGE_TYPE_TEXT and not body and row.media_name:
            body = row.media_name
        if row.contact_name:
            body = row.contact_name
        if row.poll_question:
            body = row.poll_question

        external_id = f"wa-msg-{row.message_id}"
        reply_external_id = reader.quote_external_id(row.quote_row_id)

        attachments = self._map_attachments(row, evidence_root, media_resolver=media_resolver)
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
                reaction=reaction.reaction,
                participant_external_id=jid_to_profile_id(reaction.reactor_jid),
                reacted_time=normalize_timestamp(reaction.timestamp_raw),
                metadata={"reactor_jid": reaction.reactor_jid},
            )
            for reaction in reader.reactions_for_message(row.message_id)
        ]

        metadata = self._message_metadata(row)
        message = Message(
            external_message_id=external_id,
            timestamp_utc=normalize_timestamp(row.timestamp_raw),
            message_type=message_type,
            sender_external_id="self" if row.from_me else sender_profile,
            receiver_external_id=sender_profile if row.from_me else "self",
            body=body,
            reply_to_external_id=reply_external_id,
            forwarded=row.forwarded,
            edited=row.edited,
            deleted=row.deleted,
            recovered=recovered,
            attachments=attachments,
            reactions=reactions,
            call=call,
            location=location,
            metadata=metadata,
        )

        event_type = metadata.get("timeline_event_type", "message_sent" if row.from_me else "message_received")
        _ = event_type

        if row.edited:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="message_edited",
                    title="Message edited",
                    description=(body or "")[:120],
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:whatsapp:message_edited:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )
        if row.starred:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="message_starred",
                    title="Message starred",
                    description=(body or "")[:120],
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:whatsapp:message_starred:{external_id}",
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
                    dedup_key=f"messaging:whatsapp:attachment:{external_id}",
                    metadata={"external_message_id": external_id, "filename": attachments[0].filename, "app_key": self.app_key},
                )
            )
        if row.view_once:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="view_once_media",
                    title="View-once media",
                    description=attachments[0].filename if attachments else body,
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:whatsapp:view_once:{external_id}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )
        if location:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="location_shared",
                    title="Location shared",
                    description=location.address or f"{location.latitude}, {location.longitude}",
                    event_timestamp_utc=message.timestamp_utc,
                    dedup_key=f"messaging:whatsapp:location:{external_id}",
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
                    dedup_key=f"messaging:whatsapp:poll:{external_id}",
                    metadata={
                        "external_message_id": external_id,
                        "options": row.poll_options,
                        "votes": row.poll_votes,
                        "app_key": self.app_key,
                    },
                )
            )
        for reaction in reactions:
            timeline_events.append(
                ParsedTimelineEvent(
                    event_type="reaction_added",
                    title="Reaction added",
                    description=reaction.reaction,
                    event_timestamp_utc=reaction.reacted_time or message.timestamp_utc,
                    dedup_key=f"messaging:whatsapp:reaction:{external_id}:{reaction.participant_external_id}:{reaction.reaction}",
                    metadata={"external_message_id": external_id, "app_key": self.app_key},
                )
            )

        return message, timeline_events

    @staticmethod
    def _resolve_conversation_type(chat: WhatsAppChatRow) -> str:
        if chat.is_community:
            return CONVERSATION_CHANNEL
        if chat.is_group:
            return CONVERSATION_GROUP
        return CONVERSATION_PRIVATE

    @staticmethod
    def _conversation_display_name(chat: WhatsAppChatRow, reader: WhatsAppDatabaseReader) -> str:
        if chat.subject:
            return chat.subject
        profile = reader.profile_for_jid(chat.jid)
        if profile:
            return profile.display_name or profile.push_name or jid_to_profile_id(chat.jid) or chat.jid
        if chat.last_message_preview and not chat.is_group:
            return jid_to_profile_id(chat.jid) or chat.jid
        return jid_to_profile_id(chat.jid) or chat.jid

    @staticmethod
    def _conversation_metadata(chat: WhatsAppChatRow, schema_version: Optional[int]) -> Dict[str, object]:
        metadata: Dict[str, object] = {
            "schema_version": schema_version,
            "archived": chat.archived,
            "pinned": chat.pinned,
            "muted": chat.muted,
            "unread_count": chat.unread_count,
            "last_activity": normalize_timestamp(chat.last_activity) if chat.last_activity else None,
            "last_message_preview": chat.last_message_preview,
            "last_sender_jid": chat.last_sender_jid,
            "last_sender": jid_to_profile_id(chat.last_sender_jid),
        }
        if chat.description:
            metadata["group_description"] = chat.description
        if chat.group_creator_jid:
            metadata["group_creator"] = chat.group_creator_jid
        if chat.invite_link:
            metadata["invite_link"] = chat.invite_link
        if chat.is_community:
            metadata["community"] = True
            metadata["parent_community_jid"] = chat.parent_community_jid
        return metadata

    @staticmethod
    def _message_metadata(row: WhatsAppMessageRow) -> Dict[str, object]:
        metadata: Dict[str, object] = {
            "from_me": row.from_me,
            "status": row.status,
            "media_wa_type": row.media_wa_type,
            "timeline_event_type": "message_sent" if row.from_me else "message_received",
            "starred": row.starred,
            "frequently_forwarded": row.frequently_forwarded,
            "view_once": row.view_once,
            "ephemeral": row.ephemeral,
            "disappearing_timer": row.disappearing_timer,
            "sent_timestamp": normalize_timestamp(row.sent_timestamp) if row.sent_timestamp else None,
            "delivered_timestamp": normalize_timestamp(row.delivered_timestamp) if row.delivered_timestamp else None,
            "read_timestamp": normalize_timestamp(row.read_timestamp) if row.read_timestamp else None,
            "received_timestamp": normalize_timestamp(row.received_timestamp) if row.received_timestamp else None,
        }
        if row.contact_phone:
            metadata["contact"] = {
                "name": row.contact_name,
                "phone": row.contact_phone,
                "organization": row.contact_organization,
                "email": row.contact_email,
            }
        if row.poll_question:
            metadata["poll"] = {
                "question": row.poll_question,
                "options": row.poll_options,
                "votes": row.poll_votes,
            }
        if row.media_name:
            metadata["media_name"] = row.media_name
        if row.media_mime_type:
            metadata["mime_type"] = row.media_mime_type
        if row.deleted:
            metadata["deleted"] = True
            metadata["revoked"] = True
        return metadata

    def _parse_wal_recovered_messages(
        self,
        parse_path: str,
        context: ParserContext,
        source: ParserSource,
        evidence_root: Path,
        seen_message_ids: Set[int],
        warnings: List[str],
        *,
        media_resolver: Optional[MediaFileResolver] = None,
    ) -> Dict[str, List[tuple[Message, List[ParsedTimelineEvent]]]]:
        merged_path, cleanup = prepare_wal_merged_database(parse_path)
        if merged_path == Path(parse_path):
            return {}
        recovered_by_jid: Dict[str, List[tuple[Message, List[ParsedTimelineEvent]]]] = {}
        try:
            with WhatsAppDatabaseReader(str(merged_path)) as reader:
                try:
                    chats = reader.iter_chats()
                except Exception as exc:
                    warnings.append(f"WAL merge chat list failed: {exc}")
                    chats = reader._chats_from_messages()
                for chat in chats:
                    extra_rows = [
                        row for row in reader.iter_messages_for_chat(chat) if row.message_id not in seen_message_ids
                    ]
                    if not extra_rows:
                        continue
                    seen_profiles: Set[str] = set()
                    participants: List[Participant] = []
                    recovered_messages: List[tuple[Message, List[ParsedTimelineEvent]]] = []
                    for row in extra_rows:
                        try:
                            recovered_messages.append(
                                self._map_message_row(
                                    reader,
                                    row,
                                    chat,
                                    evidence_root,
                                    seen_profiles,
                                    participants,
                                    recovered=True,
                                    media_resolver=media_resolver,
                                )
                            )
                        except Exception as exc:
                            warnings.append(
                                f"Skipped WAL-recovered message {row.message_id} in {chat.jid}: {exc}"
                            )
                    if recovered_messages:
                        recovered_by_jid[chat.jid] = recovered_messages
                        warnings.append(
                            f"Recovered {len(recovered_messages)} additional message(s) from WAL for {chat.jid}"
                        )
        except Exception as exc:
            warnings.append(f"WAL merge parsing failed: {exc}")
        finally:
            cleanup()
        return recovered_by_jid

    @staticmethod
    def _merge_recovered_messages(
        parsed: ParsedMessagingData,
        recovered_by_jid: Dict[str, List[tuple[Message, List[ParsedTimelineEvent]]]],
        warnings: List[str],
    ) -> None:
        conversation_map = {
            conversation.conversation.external_conversation_id: conversation
            for conversation in parsed.conversations
            if conversation.conversation.external_conversation_id
        }
        for jid, recovered_messages in recovered_by_jid.items():
            target = conversation_map.get(jid)
            if target is None:
                warnings.append(f"WAL messages found for unknown chat {jid}; skipped merge")
                continue
            for message, timeline_events in recovered_messages:
                target.messages.append(message)
                parsed.timeline_events.extend(timeline_events)

    @staticmethod
    def _resolve_sender_profile(reader: WhatsAppDatabaseReader, row: WhatsAppMessageRow, chat: WhatsAppChatRow) -> Optional[str]:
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
    def _map_attachments(
        row: WhatsAppMessageRow,
        evidence_root: Path,
        *,
        media_resolver: Optional[MediaFileResolver] = None,
    ) -> List[Attachment]:
        media_labels = {
            1: "image.jpg",
            2: "voice_note.opus",
            3: "video.mp4",
            4: "audio.mp3",
            5: "contact.vcf",
            9: "document.bin",
            13: "sticker.webp",
            20: "call",
        }
        if row.media_wa_type == 0 and not row.media_name and not row.thumb_image:
            return []
        if row.media_name:
            filename = Path(row.media_name).name
        elif row.thumb_image:
            filename = "thumbnail.jpg"
        else:
            filename = media_labels.get(row.media_wa_type, "attachment.bin")
        attachment_type = "voice_note" if row.media_wa_type == 2 else None
        if row.media_wa_type == 8:
            attachment_type = "gif"
        if row.media_wa_type == 13:
            attachment_type = "sticker"
        return [
            Attachment(
                filename=filename,
                mime_type=row.media_mime_type,
                size=row.media_size,
                thumbnail=row.thumb_image,
                source_path=WhatsAppParser._resolve_media_source_path(
                    evidence_root,
                    row.media_name or filename,
                    media_resolver=media_resolver,
                ),
                metadata={
                    "media_wa_type": row.media_wa_type,
                    "caption": row.media_caption,
                    "duration_seconds": row.media_duration,
                    "width": row.media_width,
                    "height": row.media_height,
                    "attachment_type": attachment_type,
                    "view_once": row.view_once,
                },
            )
        ]

    def _map_call_log_to_message(self, call) -> tuple[Optional[Message], List[ParsedTimelineEvent]]:
        timeline_events = [self._timeline_for_call(call)]
        call_kind = "video" if call.video_call else "voice"
        direction = "outgoing" if call.from_me else "incoming"
        if call.is_missed:
            body = f"Missed {call_kind} call"
        elif call.duration_seconds and call.duration_seconds > 0:
            body = f"{direction.capitalize()} {call_kind} call ({call.duration_seconds}s)"
        else:
            body = f"{direction.capitalize()} {call_kind} call"

        peer = jid_to_profile_id(call.jid) or call.jid
        call_record = MessageCall(
            call_type=call_kind,
            call_direction=direction,
            duration_seconds=_safe_call_duration(call.duration_seconds),
            started_time=normalize_timestamp(call.timestamp_raw),
            participant_external_id=peer,
            metadata={
                "call_id": call.call_id,
                "jid": call.jid,
                "missed": call.is_missed,
                "answered": call.is_answered,
            },
        )
        message = Message(
            external_message_id=f"wa-call-{call.call_id}",
            timestamp_utc=normalize_timestamp(call.timestamp_raw),
            message_type=MESSAGE_TYPE_CALL,
            sender_external_id="self" if call.from_me else peer,
            receiver_external_id=peer if call.from_me else "self",
            body=body,
            call=call_record,
            metadata={"call_id": call.call_id, "video_call": call.video_call},
        )
        return message, timeline_events

    @staticmethod
    def _timeline_for_call(call) -> ParsedTimelineEvent:
        call_kind = "video" if call.video_call else "voice"
        direction = "Outgoing" if call.from_me else "Incoming"
        if call.is_missed:
            event_type = "call_missed"
            title = f"Missed {call_kind} call"
        elif call.duration_seconds and call.duration_seconds > 0:
            event_type = "call_ended"
            title = f"{direction} {call_kind} call ended"
        else:
            event_type = "call_started"
            title = f"{direction} {call_kind} call started"
        return ParsedTimelineEvent(
            event_type=event_type,
            title=title,
            description=f"Duration: {call.duration_seconds or 0}s",
            event_timestamp_utc=normalize_timestamp(call.timestamp_raw),
            dedup_key=f"messaging:whatsapp:call:{call.call_id}:{event_type}",
            metadata={
                "call_id": call.call_id,
                "jid": call.jid,
                "video_call": call.video_call,
                "duration_seconds": call.duration_seconds,
                "missed": call.is_missed,
                "answered": call.is_answered,
                "app_key": "whatsapp",
            },
        )

    @staticmethod
    def _resolve_media_source_path(
        evidence_root: Path,
        media_name: str,
        *,
        media_resolver: Optional[MediaFileResolver] = None,
    ) -> Optional[str]:
        if media_resolver is not None:
            resolved = media_resolver.resolve(media_name)
            if resolved is not None:
                return str(resolved)
        filename = Path(media_name).name
        search_dirs = (
            "whatsapp_images",
            "whatsapp_videos",
            "whatsapp_audio",
            "whatsapp_documents",
            "whatsapp_media",
        )
        for folder in search_dirs:
            candidate = evidence_root / folder / filename
            if candidate.exists():
                return str(candidate)
        return None
