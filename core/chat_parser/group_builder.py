"""Build group conversation metadata and membership events."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.chat_parser.models import RecoveryConversation
from core.messaging.models import CONVERSATION_CHANNEL, CONVERSATION_GROUP, CONVERSATION_PRIVATE, Conversation, ConversationMember
from core.messaging.parsers.whatsapp_db_reader import WhatsAppChatRow, WhatsAppDatabaseReader, normalize_timestamp


class GroupBuilder:
    def resolve_type(self, chat: WhatsAppChatRow) -> str:
        if chat.is_community:
            return CONVERSATION_CHANNEL
        if chat.is_group:
            return CONVERSATION_GROUP
        return CONVERSATION_PRIVATE

    def build_framework_conversation(
        self,
        context_case: str,
        context_device: str,
        chat: WhatsAppChatRow,
        reader: WhatsAppDatabaseReader,
        *,
        evidence_id: Optional[int] = None,
    ) -> Conversation:
        from core.messaging.parsers.whatsapp_db_reader import jid_to_profile_id

        return Conversation(
            case_number=context_case,
            device_uid=context_device,
            app_key="whatsapp",
            external_conversation_id=chat.jid,
            conversation_name=chat.subject or jid_to_profile_id(chat.jid),
            conversation_type=self.resolve_type(chat),
            created_time=normalize_timestamp(chat.created_timestamp) if chat.created_timestamp else None,
            evidence_id=evidence_id,
            metadata=self.conversation_metadata(chat, reader.schema_version),
        )

    def build_recovery_conversation(self, chat: WhatsAppChatRow, reader: WhatsAppDatabaseReader) -> RecoveryConversation:
        from core.messaging.parsers.whatsapp_db_reader import jid_to_profile_id

        return RecoveryConversation(
            id=chat.jid,
            title=chat.subject or jid_to_profile_id(chat.jid),
            conversation_type=self.resolve_type(chat),
            created=normalize_timestamp(chat.created_timestamp) if chat.created_timestamp else None,
            updated=normalize_timestamp(chat.last_activity) if chat.last_activity else None,
            metadata=self.conversation_metadata(chat, reader.schema_version),
        )

    def build_members(self, reader: WhatsAppDatabaseReader, group_jid: str) -> List[ConversationMember]:
        members: List[ConversationMember] = []
        for row in reader.iter_group_participants(group_jid):
            members.append(
                ConversationMember(
                    role="admin" if row.is_admin else "member",
                    joined_time=normalize_timestamp(row.join_time) if row.join_time else None,
                    left_time=normalize_timestamp(row.leave_time) if row.leave_time else None,
                    metadata={"jid": row.participant_jid},
                )
            )
        return members

    @staticmethod
    def conversation_metadata(chat: WhatsAppChatRow, schema_version: Optional[int]) -> Dict[str, Any]:
        metadata: Dict[str, Any] = {
            "schema_version": schema_version,
            "archived": chat.archived,
            "pinned": chat.pinned,
            "muted": chat.muted,
            "unread_count": chat.unread_count,
            "is_group": chat.is_group,
            "is_community": chat.is_community,
        }
        if chat.description:
            metadata["group_description"] = chat.description
        if chat.invite_link:
            metadata["invite_link"] = chat.invite_link
        if chat.is_community:
            metadata["parent_community_jid"] = chat.parent_community_jid
        return metadata
