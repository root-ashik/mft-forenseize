"""Find-or-create persistence for conversations, participants, and messages.

Translates parser output (:class:`~core.messaging.parser_base.ParsedConversation`
trees of :mod:`core.messaging.models` objects) into rows in the generic
``conversations``/``participants``/``messages``/... tables. Parsers never
touch SQL -- this builder is the only write path from parsed data into the
database, and it deduplicates on natural keys so re-running a parser is safe.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.messaging.attachment_manager import AttachmentManager
from core.messaging.models import Conversation, Message, Participant
from core.messaging.parser_base import ParsedConversation, ParsedMessagingData
from database.repositories.conversation_repository import ConversationMemberRepository, ConversationRepository
from database.repositories.message_call_repository import MessageCallRepository
from database.repositories.message_location_repository import MessageLocationRepository
from database.repositories.message_reaction_repository import MessageReactionRepository
from database.repositories.message_repository import MessageRepository
from database.repositories.participant_repository import ParticipantRepository


@dataclass
class StoredConversationResult:
    conversation: Dict[str, Any]
    participants: List[Dict[str, Any]] = field(default_factory=list)
    messages: List[Dict[str, Any]] = field(default_factory=list)
    new_message_count: int = 0


@dataclass
class StoredMessagingResult:
    conversations: List[StoredConversationResult] = field(default_factory=list)
    new_messages: int = 0

    @property
    def message_ids(self) -> List[int]:
        ids: List[int] = []
        for conversation_result in self.conversations:
            for message in conversation_result.messages:
                message_id = message.get("message_id")
                if message_id is not None:
                    ids.append(message_id)
        return ids


class ConversationBuilder:
    """Dependency-ordered storage for one :class:`~core.messaging.parser_base.ParsedMessagingData` payload."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        self.conversation_repository = ConversationRepository(db_path)
        self.participant_repository = ParticipantRepository(db_path)
        self.member_repository = ConversationMemberRepository(db_path)
        self.message_repository = MessageRepository(db_path)
        self.reaction_repository = MessageReactionRepository(db_path)
        self.call_repository = MessageCallRepository(db_path)
        self.location_repository = MessageLocationRepository(db_path)
        self.attachment_manager = AttachmentManager(db_path)

    def upsert_conversation(self, conversation: Conversation) -> Dict[str, Any]:
        existing = self.conversation_repository.find_by_external_id(
            conversation.case_number,
            conversation.device_uid,
            conversation.app_key,
            conversation.external_conversation_id,
        )
        if existing:
            updates = {
                key: value
                for key, value in conversation.to_fields().items()
                if key not in ("case_number", "device_uid", "app_key", "external_conversation_id")
                and value is not None
            }
            if updates:
                return self.conversation_repository.update(existing["conversation_id"], updates) or existing
            return existing
        return self.conversation_repository.insert(conversation.to_fields())

    def upsert_participant(self, conversation_id: int, participant: Participant) -> Dict[str, Any]:
        existing = self.participant_repository.find_by_profile_identifier(
            conversation_id, participant.profile_identifier
        )
        if existing:
            updates = {
                key: value
                for key, value in participant.to_fields(conversation_id).items()
                if key != "conversation_id" and value is not None
            }
            if updates:
                return self.participant_repository.update(existing["participant_id"], updates) or existing
            return existing
        return self.participant_repository.insert(participant.to_fields(conversation_id))

    def store(self, parsed_data: ParsedMessagingData, *, lightweight: bool = False) -> StoredMessagingResult:
        """Persist every parsed conversation and return stored rows + new-message count."""
        result = StoredMessagingResult()
        for parsed_conversation in parsed_data.conversations:
            conversation_result = self._store_conversation(parsed_conversation, lightweight=lightweight)
            result.conversations.append(conversation_result)
            result.new_messages += conversation_result.new_message_count
        return result

    def _store_conversation(self, parsed: ParsedConversation, *, lightweight: bool = False) -> StoredConversationResult:
        conversation_row = self.upsert_conversation(parsed.conversation)
        conversation_id = conversation_row["conversation_id"]

        participant_map: Dict[Optional[str], int] = {}
        participant_rows: List[Dict[str, Any]] = []
        for participant in parsed.participants:
            participant_row = self.upsert_participant(conversation_id, participant)
            participant_rows.append(participant_row)
            participant_map[participant.profile_identifier] = participant_row["participant_id"]

        for index, member in enumerate(parsed.members):
            participant_id = None
            if index < len(parsed.participants):
                participant_id = participant_map.get(parsed.participants[index].profile_identifier)
            if participant_id is None:
                continue
            self.member_repository.add_member(
                conversation_id=conversation_id,
                participant_id=participant_id,
                role=member.role,
                joined_time=member.joined_time,
                left_time=member.left_time,
                metadata_json=member.to_fields(conversation_id, participant_id).get("metadata_json"),
            )

        stored_messages: List[Dict[str, Any]] = []
        external_to_message_id: Dict[Optional[str], int] = {}
        new_message_count = 0
        existing_external_ids = self.message_repository.external_id_map(conversation_id)
        pending_rows: List[Dict[str, Any]] = []
        pending_messages: List[Message] = []

        for message in parsed.messages:
            if message.external_message_id and message.external_message_id in existing_external_ids:
                message_id = existing_external_ids[message.external_message_id]
                external_to_message_id[message.external_message_id] = message_id
                message_row = self.message_repository.find_by_id(message_id) or {
                    "message_id": message_id,
                    "external_message_id": message.external_message_id,
                }
                stored_messages.append(message_row)
                continue

            sender_id = participant_map.get(message.sender_external_id)
            receiver_id = participant_map.get(message.receiver_external_id)
            reply_to_message_id = external_to_message_id.get(message.reply_to_external_id)
            message_fields = message.to_fields(
                case_number=parsed.conversation.case_number,
                device_uid=parsed.conversation.device_uid,
                conversation_id=conversation_id,
                app_key=parsed.conversation.app_key,
                sender_participant_id=sender_id,
                receiver_participant_id=receiver_id,
                reply_to_message_id=reply_to_message_id,
            )
            pending_rows.append(message_fields)
            pending_messages.append(message)

        if pending_rows:
            inserted = self.message_repository.insert_many(pending_rows)
            for row_info, message in zip(inserted, pending_messages):
                message_id = int(row_info["message_id"])
                external_id = row_info.get("external_message_id")
                external_to_message_id[external_id] = message_id
                message_row = self.message_repository.find_by_id(message_id) or row_info
                stored_messages.append(message_row)
                new_message_count += 1
                if lightweight:
                    continue
                self._store_message_extras(
                    parsed.conversation,
                    conversation_id,
                    message_id,
                    message,
                    participant_map,
                )

        for message in parsed.messages:
            if not message.reply_to_external_id:
                continue
            message_id = external_to_message_id.get(message.external_message_id)
            reply_target_id = external_to_message_id.get(message.reply_to_external_id)
            if message_id and reply_target_id:
                self.message_repository.update(message_id, {"reply_to_message_id": reply_target_id})

        return StoredConversationResult(
            conversation=conversation_row,
            participants=participant_rows,
            messages=stored_messages,
            new_message_count=new_message_count,
        )

    def _store_message(
        self,
        conversation: Conversation,
        conversation_id: int,
        message: Message,
        participant_map: Dict[Optional[str], int],
        external_to_message_id: Dict[Optional[str], int],
    ) -> tuple[Dict[str, Any], bool]:
        existing = self.message_repository.find_by_external_id(conversation_id, message.external_message_id)
        if existing:
            return existing, False

        sender_id = participant_map.get(message.sender_external_id)
        receiver_id = participant_map.get(message.receiver_external_id)
        reply_to_message_id = external_to_message_id.get(message.reply_to_external_id)

        message_fields = message.to_fields(
            case_number=conversation.case_number,
            device_uid=conversation.device_uid,
            conversation_id=conversation_id,
            app_key=conversation.app_key,
            sender_participant_id=sender_id,
            receiver_participant_id=receiver_id,
            reply_to_message_id=reply_to_message_id,
        )
        message_row = self.message_repository.insert(message_fields)
        message_id = message_row["message_id"]

        stored_attachments = self.attachment_manager.store_attachments(
            message_id,
            message.attachments,
            conversation.case_number,
            conversation.device_uid,
        )
        primary_attachment_id = self.attachment_manager.primary_attachment_id(stored_attachments)
        if primary_attachment_id is not None:
            message_row = self.message_repository.update(
                message_id, {"attachment_id": primary_attachment_id}
            ) or message_row

        for reaction in message.reactions:
            participant_id = participant_map.get(reaction.participant_external_id)
            self.reaction_repository.insert(reaction.to_fields(message_id, participant_id))

        if message.call:
            participant_id = participant_map.get(message.call.participant_external_id)
            self.call_repository.insert(
                message.call.to_fields(conversation_id, message_id, participant_id)
            )

        if message.location:
            self.location_repository.insert(message.location.to_fields(message_id))

        return message_row, True

    def _store_message_extras(
        self,
        conversation: Conversation,
        conversation_id: int,
        message_id: int,
        message: Message,
        participant_map: Dict[Optional[str], int],
    ) -> None:
        stored_attachments = self.attachment_manager.store_attachments(
            message_id,
            message.attachments,
            conversation.case_number,
            conversation.device_uid,
        )
        primary_attachment_id = self.attachment_manager.primary_attachment_id(stored_attachments)
        if primary_attachment_id is not None:
            self.message_repository.update(message_id, {"attachment_id": primary_attachment_id})

        for reaction in message.reactions:
            participant_id = participant_map.get(reaction.participant_external_id)
            self.reaction_repository.insert(reaction.to_fields(message_id, participant_id))

        if message.call:
            participant_id = participant_map.get(message.call.participant_external_id)
            self.call_repository.insert(
                message.call.to_fields(conversation_id, message_id, participant_id)
            )

        if message.location:
            self.location_repository.insert(message.location.to_fields(message_id))
